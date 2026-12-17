//! Captura WASAPI de micrófonos, lectura/escritura WAV 16 kHz y reproducción Windows.

use std::fs::File;
use std::io::{Read, Write};
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use wasapi::{DeviceEnumerator, Direction, SampleType, StreamMode};

use super::pcm::{
    LinearResampler, SampleFormat, TARGET_SAMPLE_RATE, decode_to_mono_f32,
};
use super::sources::Com;

const POLL_SLEEP: Duration = Duration::from_millis(20);
const BUFFER_DURATION_HNS: i64 = 2_000_000;
const FIRST_FRAME_TIMEOUT: Duration = Duration::from_secs(6);
const COMPLETION_GRACE: Duration = Duration::from_secs(2);

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MicDevice {
    pub id: String,
    pub name: String,
}

#[derive(Debug, Clone)]
pub struct CaptureOutput {
    pub endpoint_name: String,
    pub samples: Vec<i16>,
}

pub fn discover_microphones() -> Result<Vec<MicDevice>, String> {
    let _com = Com::enter()?;
    let enumerator =
        DeviceEnumerator::new().map_err(|e| format!("No se pudo iniciar WASAPI: {e}"))?;
    let default_id = enumerator
        .get_default_device(Direction::Capture)
        .ok()
        .and_then(|d| d.get_id().ok());
    let collection = enumerator
        .get_device_collection(Direction::Capture)
        .map_err(|e| format!("No se pudieron listar micrófonos: {e}"))?;

    let mut devices = Vec::new();
    for item in &collection {
        let Ok(device) = item else {
            continue;
        };
        let (Ok(id), Ok(name)) = (device.get_id(), device.get_friendlyname()) else {
            continue;
        };
        let trimmed = name.trim().to_string();
        if trimmed.is_empty() || devices.iter().any(|d: &MicDevice| d.id == id) {
            continue;
        }
        devices.push(MicDevice { id, name: trimmed });
    }
    devices.sort_by(|a, b| {
        let a_def = default_id.as_deref() == Some(a.id.as_str());
        let b_def = default_id.as_deref() == Some(b.id.as_str());
        b_def.cmp(&a_def).then_with(|| a.name.cmp(&b.name))
    });
    Ok(devices)
}

pub fn capture_microphone(
    device_id: Option<&str>,
    duration: Option<Duration>,
    stop: &Arc<AtomicBool>,
    mut on_chunk: impl FnMut(&[i16]),
) -> Result<CaptureOutput, String> {
    let _com = Com::enter()?;
    let enumerator =
        DeviceEnumerator::new().map_err(|e| format!("WASAPI enumerador: {e}"))?;
    let device = match device_id {
        Some(id) if !id.is_empty() => enumerator.get_device(id),
        _ => enumerator.get_default_device(Direction::Capture),
    }
    .map_err(|e| format!("No se encontró el micrófono seleccionado: {e}"))?;
    let endpoint_name = device
        .get_friendlyname()
        .unwrap_or_else(|_| "Micrófono predeterminado".into());

    let mut audio_client = device
        .get_iaudioclient()
        .map_err(|e| format!("WASAPI cliente: {e}"))?;
    let mix_format = audio_client
        .get_mixformat()
        .map_err(|e| format!("WASAPI mixformat: {e}"))?;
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
        .map_err(|e| format!("No se pudo abrir el micrófono: {e}"))?;
    let capture_client = audio_client
        .get_audiocaptureclient()
        .map_err(|e| format!("WASAPI capture client: {e}"))?;
    let buffer_frames = audio_client
        .get_buffer_size()
        .map_err(|e| format!("WASAPI búfer: {e}"))? as usize;
    let mut raw_buf = vec![0u8; buffer_frames.max(4096) * block_align.max(4)];

    audio_client
        .start_stream()
        .map_err(|e| format!("No se pudo iniciar la captura: {e}"))?;

    let target_samples = duration.map(|d| (d.as_secs_f64() * f64::from(TARGET_SAMPLE_RATE)).round() as usize);
    let mut recorded = Vec::with_capacity(target_samples.unwrap_or(0));
    let mut mono_buf = Vec::with_capacity(buffer_frames);
    let mut chunk_pcm = Vec::with_capacity(4096);
    let mut resampler = LinearResampler::new(src_rate, TARGET_SAMPLE_RATE);
    let start_time = Instant::now();
    let mut first_frame_at: Option<Instant> = None;

    while !stop.load(Ordering::Acquire) {
        let mut read_any = false;
        while !stop.load(Ordering::Acquire) {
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
            if first_frame_at.is_none() {
                first_frame_at = Some(Instant::now());
            }
            let byte_len = (frames as usize) * block_align;
            if info.flags.silent {
                mono_buf.clear();
                mono_buf.resize(frames as usize, 0.0);
            } else {
                decode_to_mono_f32(&raw_buf[..byte_len], channels, sample_format, &mut mono_buf);
            }
            chunk_pcm.clear();
            resampler.process(&mono_buf, &mut chunk_pcm);
            if !chunk_pcm.is_empty() {
                on_chunk(&chunk_pcm);
                if target_samples.is_some() {
                    recorded.extend_from_slice(&chunk_pcm);
                }
            }
            if let Some(limit) = target_samples
                && recorded.len() >= limit
            {
                recorded.truncate(limit);
                let _ = audio_client.stop_stream();
                return Ok(CaptureOutput { endpoint_name, samples: recorded });
            }
        }

        if first_frame_at.is_none() && start_time.elapsed() >= FIRST_FRAME_TIMEOUT {
            let _ = audio_client.stop_stream();
            return Err(format!(
                "{endpoint_name} aceptó la conexión pero no entregó audio. Revisá que no esté silenciado y que Windows le permita el acceso al micrófono."
            ));
        }
        if let (Some(dur), Some(started)) = (duration, first_frame_at)
            && started.elapsed() >= dur + COMPLETION_GRACE
        {
            break;
        }
        if !read_any {
            thread::sleep(POLL_SLEEP);
        }
    }

    let _ = audio_client.stop_stream();
    if duration.is_some() && first_frame_at.is_none() && !stop.load(Ordering::Acquire) {
        return Err(format!(
            "{endpoint_name} aceptó la conexión pero no entregó audio. Revisá que no esté silenciado y que Windows le permita el acceso al micrófono."
        ));
    }
    Ok(CaptureOutput { endpoint_name, samples: recorded })
}

pub fn read_pcm_wav_16k_mono(path: &Path) -> Result<Vec<i16>, String> {
    let mut file = File::open(path)
        .map_err(|e| format!("No se pudo abrir {}: {e}", path.display()))?;
    let mut raw = Vec::new();
    file.read_to_end(&mut raw)
        .map_err(|e| format!("Error leyendo {}: {e}", path.display()))?;
    if raw.len() < 2 {
        return Err("El archivo de audio está vacío.".into());
    }
    if raw.len() > 44 && &raw[0..4] == b"RIFF" && &raw[8..12] == b"WAVE" {
        return decode_wav_to_16k_mono(&raw);
    }
    Ok(raw
        .chunks_exact(2)
        .map(|b| i16::from_le_bytes([b[0], b[1]]))
        .collect())
}

fn decode_wav_to_16k_mono(raw: &[u8]) -> Result<Vec<i16>, String> {
    let mut pos = 12usize;
    let mut channels = 1u16;
    let mut sample_rate = TARGET_SAMPLE_RATE;
    let mut bits_per_sample = 16u16;
    let mut data_slice: Option<&[u8]> = None;
    while pos + 8 <= raw.len() {
        let id = &raw[pos..pos + 4];
        let size = u32::from_le_bytes([raw[pos + 4], raw[pos + 5], raw[pos + 6], raw[pos + 7]])
            as usize;
        let start = pos + 8;
        let end = start.saturating_add(size).min(raw.len());
        if id == b"fmt " && end - start >= 16 {
            channels = u16::from_le_bytes([raw[start + 2], raw[start + 3]]);
            sample_rate = u32::from_le_bytes([
                raw[start + 4],
                raw[start + 5],
                raw[start + 6],
                raw[start + 7],
            ]);
            bits_per_sample = u16::from_le_bytes([raw[start + 14], raw[start + 15]]);
        } else if id == b"data" {
            data_slice = Some(&raw[start..end]);
        }
        pos = start.saturating_add(size + (size & 1));
    }
    let data = data_slice.unwrap_or(&raw[44..]);
    if channels == 1 && sample_rate == TARGET_SAMPLE_RATE && bits_per_sample == 16 {
        return Ok(data
            .chunks_exact(2)
            .map(|b| i16::from_le_bytes([b[0], b[1]]))
            .collect());
    }
    let fmt = match bits_per_sample {
        16 => SampleFormat::I16,
        32 => SampleFormat::F32,
        _ => return Err(format!("Formato WAV no soportado ({bits_per_sample} bits)")),
    };
    let mut mono = Vec::new();
    decode_to_mono_f32(data, channels.max(1), fmt, &mut mono);
    let mut out = Vec::new();
    let mut resampler = LinearResampler::new(sample_rate.max(1), TARGET_SAMPLE_RATE);
    resampler.process(&mono, &mut out);
    Ok(out)
}

#[derive(Debug)]
pub struct Recording(std::path::PathBuf);

impl Recording {
    pub fn new(samples: &[i16]) -> Result<Self, String> {
        let stamp = std::time::UNIX_EPOCH.elapsed().unwrap_or_default().as_nanos();
        let path = std::env::temp_dir().join(format!("auditext-mic-{}-{stamp}.wav", std::process::id()));
        let file = File::options().write(true).create_new(true).open(&path)
            .map_err(|err| format!("No se pudo crear la grabación de prueba: {err}"))?;
        let recording = Self(path);
        write_wav_16k_mono(file, samples)?;
        Ok(recording)
    }

    pub fn play(&self) -> Result<(), String> {
        play_wav_async(&self.0)
    }
}

impl Drop for Recording {
    fn drop(&mut self) {
        if let Err(err) = std::fs::remove_file(&self.0) {
            eprintln!("No se pudo borrar la grabación de prueba: {err}");
        }
    }
}

fn write_wav_16k_mono(mut file: File, samples: &[i16]) -> Result<(), String> {
    let data_bytes = (samples.len() * 2) as u32;
    let riff_size = 36u32.saturating_add(data_bytes);
    let mut header = [0u8; 44];
    header[0..4].copy_from_slice(b"RIFF");
    header[4..8].copy_from_slice(&riff_size.to_le_bytes());
    header[8..12].copy_from_slice(b"WAVE");
    header[12..16].copy_from_slice(b"fmt ");
    header[16..20].copy_from_slice(&16u32.to_le_bytes());
    header[20..22].copy_from_slice(&1u16.to_le_bytes());
    header[22..24].copy_from_slice(&1u16.to_le_bytes());
    header[24..28].copy_from_slice(&TARGET_SAMPLE_RATE.to_le_bytes());
    header[28..32].copy_from_slice(&(TARGET_SAMPLE_RATE * 2).to_le_bytes());
    header[32..34].copy_from_slice(&2u16.to_le_bytes());
    header[34..36].copy_from_slice(&16u16.to_le_bytes());
    header[36..40].copy_from_slice(b"data");
    header[40..44].copy_from_slice(&data_bytes.to_le_bytes());
    file.write_all(&header)
        .map_err(|e| format!("Error escribiendo cabecera WAV: {e}"))?;
    let mut pcm = Vec::with_capacity(samples.len() * 2);
    for &s in samples {
        pcm.extend_from_slice(&s.to_le_bytes());
    }
    file.write_all(&pcm)
        .map_err(|e| format!("Error escribiendo muestras WAV: {e}"))
}

#[cfg(windows)]
#[link(name = "winmm")]
unsafe extern "system" {
    fn PlaySoundW(
        psz_sound: *const u16,
        hmod: *mut std::ffi::c_void,
        fdw_sound: u32,
    ) -> i32;
}

#[cfg(windows)]
const SND_ASYNC: u32 = 0x0001;
#[cfg(windows)]
const SND_NODEFAULT: u32 = 0x0002;
#[cfg(windows)]
const SND_FILENAME: u32 = 0x0002_0000;

pub fn play_wav_async(path: &Path) -> Result<(), String> {
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let mut wide: Vec<u16> = path.as_os_str().encode_wide().collect();
        wide.push(0);
        let ok = unsafe { PlaySoundW(wide.as_ptr(), std::ptr::null_mut(), SND_FILENAME | SND_ASYNC | SND_NODEFAULT) };
        if ok == 0 {
            return Err("No se pudo reproducir la grabación de prueba.".into());
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        let _ = path;
        Err("Reproducción WAV solo disponible en Windows.".into())
    }
}

pub fn stop_playback() {
    #[cfg(windows)]
    unsafe {
        PlaySoundW(std::ptr::null(), std::ptr::null_mut(), 0);
    }
}
