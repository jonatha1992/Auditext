//! Control de pausa/detención y captura WASAPI loopback de audio del sistema.

use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use crossbeam_channel::{Receiver, Sender, TryRecvError, bounded};
use wasapi::{AudioClient, DeviceEnumerator, Direction, SampleType, StreamMode, WaveFormat};

use super::sources::{Com, Source, executable};

use super::pcm::{
    CHUNK_SAMPLES, LinearResampler, SampleFormat, SilenceGate, TARGET_SAMPLE_RATE,
    decode_to_mono_f32, pcm16_to_le_bytes,
};

const POLL_SLEEP: Duration = Duration::from_millis(40);
const BUFFER_DURATION_HNS: i64 = 2_000_000;

#[derive(Debug, Default)]
pub struct AudioControl {
    paused: AtomicBool,
    stopped: AtomicBool,
}

impl AudioControl {
    pub fn new() -> Arc<Self> {
        Arc::new(Self::default())
    }

    pub fn is_paused(&self) -> bool {
        self.paused.load(Ordering::Acquire)
    }

    pub fn set_paused(&self, paused: bool) {
        self.paused.store(paused, Ordering::Release);
    }

    pub fn toggle_paused(&self) -> bool {
        let next = !self.is_paused();
        self.set_paused(next);
        next
    }

    pub fn is_stopped(&self) -> bool {
        self.stopped.load(Ordering::Acquire)
    }

    pub fn stop(&self) {
        self.stopped.store(true, Ordering::Release);
    }
}

pub struct Capture {
    cancel: Sender<()>,
    worker: JoinHandle<()>,
}

impl Capture {
    pub fn spawn(
        source: Source,
        control: Arc<AudioControl>,
        pcm_tx: Sender<Vec<u8>>,
        on_error: impl FnOnce(String) + Send + 'static,
    ) -> Self {
        let (cancel, cancelled) = bounded(0);
        let worker = thread::Builder::new()
            .name("resolver-audio".into())
            .spawn(move || {
                if let Err(err) = run_loopback(&source, &control, &pcm_tx, &cancelled)
                    && !control.is_stopped() && cancelled.try_recv() == Err(TryRecvError::Empty)
                {
                    on_error(format!("No se pudo escuchar desde {}: {err}", source.label()));
                }
            })
            .expect("no se pudo crear el hilo de audio");
        Self { cancel, worker }
    }

    pub fn is_running(&self) -> bool {
        !self.worker.is_finished()
    }

    pub fn stop(self) {
        drop(self.cancel);
        if self.worker.join().is_err() {
            eprintln!("[audio] terminó inesperadamente el hilo de captura");
        }
    }
}

fn open_source(source: &Source) -> Result<(AudioClient, WaveFormat, StreamMode), String> {
    if let Source::Application { exe, pid } = source {
        if !executable(*pid).is_some_and(|path| path.eq_ignore_ascii_case(exe)) {
            return Err("La aplicación ya no está disponible.".into());
        }
        let client = AudioClient::new_application_loopback_client(*pid, true)
            .map_err(|e| format!("WASAPI aplicación: {e}"))?;
        let format = WaveFormat::new(32, 32, SampleType::Float, 48000, 2, None);
        let mode = StreamMode::EventsShared { autoconvert: true, buffer_duration_hns: 0 };
        return Ok((client, format, mode));
    }
    let enumerator = DeviceEnumerator::new().map_err(|e| format!("WASAPI enumerador: {e}"))?;
    let device = if let Source::Device { id, .. } = source {
        enumerator.get_device(id)
    } else {
        enumerator.get_default_device(Direction::Render)
    }.map_err(|e| format!("Sin dispositivo de salida: {e}"))?;
    let client = device.get_iaudioclient().map_err(|e| format!("WASAPI cliente: {e}"))?;
    let format = client.get_mixformat().map_err(|e| format!("WASAPI mixformat: {e}"))?;
    let mode = StreamMode::PollingShared { autoconvert: false, buffer_duration_hns: BUFFER_DURATION_HNS };
    Ok((client, format, mode))
}

fn run_loopback(
    source: &Source,
    control: &AudioControl,
    pcm_tx: &Sender<Vec<u8>>,
    cancelled: &Receiver<()>,
) -> Result<(), String> {
    let _com = Com::enter()?;
    let (mut audio_client, mix_format, mode) = open_source(source)?;
    let event_driven = matches!(mode, StreamMode::EventsShared { .. });
    let running = || !control.is_stopped() && cancelled.try_recv() == Err(TryRecvError::Empty);
    let src_rate = mix_format.get_samplespersec();
    let channels = mix_format.get_nchannels();
    let bits = mix_format.get_bitspersample();
    let block_align = mix_format.get_blockalign() as usize;
    let sample_format = match (mix_format.get_subformat(), bits) {
        (Ok(SampleType::Float), 32) => SampleFormat::F32,
        (Ok(SampleType::Int), 16) => SampleFormat::I16,
        (Ok(SampleType::Int), 32) => SampleFormat::I32,
        _ => return Err(format!("Formato WASAPI no soportado ({bits} bits)")),
    };

    let mode = StreamMode::PollingShared {
        autoconvert: false,
        buffer_duration_hns: BUFFER_DURATION_HNS,
    };
    audio_client
        .initialize_client(&mix_format, Direction::Capture, mode, None)
        .map_err(|e| format!("WASAPI loopback init: {e}"))?;
    let event = if event_driven {
        Some(audio_client.set_get_eventhandle().map_err(|e| format!("WASAPI evento: {e}"))?)
    } else {
        None
    };
    let capture_client = audio_client
        .get_audiocaptureclient()
        .map_err(|e| format!("WASAPI capture client: {e}"))?;
    let buffer_frames = if event_driven {
        (src_rate / 10) as usize
    } else {
        audio_client.get_buffer_size().map_err(|e| format!("WASAPI tamaño de búfer: {e}"))? as usize
    };
    let mut raw_buf = vec![0u8; buffer_frames.max(4096) * block_align.max(4)];

    audio_client
        .start_stream()
        .map_err(|e| format!("WASAPI start_stream: {e}"))?;

    let mut mono_buf: Vec<f32> = Vec::with_capacity(buffer_frames);
    let mut resampler = LinearResampler::new(src_rate, TARGET_SAMPLE_RATE);
    let mut pcm_queue: Vec<i16> = Vec::with_capacity(CHUNK_SAMPLES * 2);
    let mut gate = SilenceGate::default_speech();
    let mut was_paused = false;

    while running() {
        let mut read_any = false;
        while running() {
            let next_frames = capture_client
                .get_next_packet_size()
                .map_err(|e| format!("WASAPI packet size: {e}"))?
                .unwrap_or(0) as usize;
            if next_frames == 0 {
                break;
            }
            let needed = next_frames * block_align;
            if raw_buf.len() < needed {
                raw_buf.resize(needed, 0);
            }
            let (frames, info) = capture_client
                .read_from_device(&mut raw_buf[..needed])
                .map_err(|e| format!("WASAPI read: {e}"))?;
            if frames == 0 {
                break;
            }
            read_any = true;

            if control.is_paused() {
                if !was_paused {
                    pcm_queue.clear();
                    resampler.reset();
                    gate.reset();
                    was_paused = true;
                }
                continue;
            }
            was_paused = false;

            if info.flags.silent && !gate.is_hangover_active() {
                pcm_queue.clear();
                continue;
            }

            let byte_len = (frames as usize) * block_align;
            decode_to_mono_f32(&raw_buf[..byte_len], channels, sample_format, &mut mono_buf);
            resampler.process(&mono_buf, &mut pcm_queue);

            while pcm_queue.len() >= CHUNK_SAMPLES {
                let (forward, _rms) = gate.evaluate(&pcm_queue[..CHUNK_SAMPLES]);
                if forward {
                    let payload = pcm16_to_le_bytes(&pcm_queue[..CHUNK_SAMPLES]);
                    let _ = pcm_tx.try_send(payload);
                }
                pcm_queue.drain(..CHUNK_SAMPLES);
            }
        }

        if !read_any && running() {
            if let Some(event) = &event {
                match event.wait_for_event(POLL_SLEEP.as_millis() as u32) {
                    Ok(()) | Err(wasapi::WasapiError::EventTimeout) => {}
                    Err(err) => return Err(format!("WASAPI espera: {err}")),
                }
            } else {
                let _ = cancelled.recv_timeout(POLL_SLEEP);
            }
        }
    }

    audio_client.stop_stream().map_err(|e| format!("WASAPI stop_stream: {e}"))
}
