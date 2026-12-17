//! Cálculo de nivel de audio (RMS/pico/media) y diagnóstico de prueba de micrófono.

use crate::audio::pcm::rms_i16;

pub const AUDIBLE_LEVEL: f32 = 0.0001;
pub const LOW_SIGNAL_RMS: f32 = 0.015;
pub const CLIPPING_PEAK: f32 = 0.98;
pub const MIN_CAPTURE_RATIO: f32 = 0.8;
pub const TEST_DURATION_SECS: f32 = 5.0;

#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct LevelStats {
    pub mean_abs: f32,
    pub rms: f32,
    pub peak: f32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum StatusTone {
    Muted,
    Ok,
    Warn,
    Danger,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LiveLevelState {
    Silent,
    Low,
    Ok,
    Saturated,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum SignalDiagnosis {
    Silent,
    Partial {
        captured_secs: f32,
        requested_secs: f32,
    },
    Saturated,
    Low,
    Ok,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EvaluationSummary {
    pub headline: String,
    pub detail: String,
    pub usable: bool,
    pub tone: StatusTone,
}

pub fn compute_level_stats(samples: &[i16]) -> LevelStats {
    if samples.is_empty() {
        return LevelStats::default();
    }
    let mut sum_abs = 0.0f64;
    let mut max_abs = 0.0f32;
    for &s in samples {
        let norm = (f32::from(s) / 32_768.0).abs().min(1.0);
        sum_abs += f64::from(norm);
        if norm > max_abs {
            max_abs = norm;
        }
    }
    LevelStats {
        mean_abs: (sum_abs / (samples.len() as f64)) as f32,
        rms: rms_i16(samples),
        peak: max_abs,
    }
}

pub fn meter_fill(peak: f32) -> f32 {
    (peak * 4.0).clamp(0.0, 1.0)
}

pub fn diagnose_live_level(stats: LevelStats) -> LiveLevelState {
    if stats.peak >= CLIPPING_PEAK {
        LiveLevelState::Saturated
    } else if stats.mean_abs < AUDIBLE_LEVEL {
        LiveLevelState::Silent
    } else if stats.rms < LOW_SIGNAL_RMS {
        LiveLevelState::Low
    } else {
        LiveLevelState::Ok
    }
}

pub fn live_level_label(state: LiveLevelState) -> (&'static str, StatusTone) {
    match state {
        LiveLevelState::Silent => ("Sin señal", StatusTone::Muted),
        LiveLevelState::Low => ("Señal baja", StatusTone::Warn),
        LiveLevelState::Ok => ("Señal OK", StatusTone::Ok),
        LiveLevelState::Saturated => ("Señal saturada", StatusTone::Danger),
    }
}

pub fn is_partial_capture(captured_secs: f32, requested_secs: f32) -> bool {
    requested_secs > 0.0 && captured_secs < requested_secs * MIN_CAPTURE_RATIO
}

pub fn diagnose_recording(
    stats: LevelStats,
    captured_secs: f32,
    requested_secs: f32,
) -> SignalDiagnosis {
    if stats.mean_abs < AUDIBLE_LEVEL {
        SignalDiagnosis::Silent
    } else if is_partial_capture(captured_secs, requested_secs) {
        SignalDiagnosis::Partial {
            captured_secs,
            requested_secs,
        }
    } else if stats.peak >= CLIPPING_PEAK {
        SignalDiagnosis::Saturated
    } else if stats.rms < LOW_SIGNAL_RMS {
        SignalDiagnosis::Low
    } else {
        SignalDiagnosis::Ok
    }
}

pub fn evaluate_recording(
    stats: LevelStats,
    captured_secs: f32,
    requested_secs: f32,
    endpoint_name: &str,
    transcription: &str,
) -> EvaluationSummary {
    let diag = diagnose_recording(stats, captured_secs, requested_secs);
    let trimmed = transcription.trim();
    match diag {
        SignalDiagnosis::Silent => EvaluationSummary {
            headline: format!(
                "Micrófono abierto, pero no entró señal · nivel {:.4} · endpoint {endpoint_name}",
                stats.mean_abs
            ),
            detail: "No se captó audio: hablá más fuerte o subí el volumen de entrada.".into(),
            usable: false,
            tone: StatusTone::Warn,
        },
        SignalDiagnosis::Partial {
            captured_secs,
            requested_secs,
        } => EvaluationSummary {
            headline: format!(
                "Grabación incompleta · {captured_secs:.1} s de {requested_secs:.0} s · nivel {:.4} · endpoint {endpoint_name}",
                stats.mean_abs
            ),
            detail: "El micrófono cortó la grabación antes de tiempo. Revisá el cable o el puerto USB y probá de nuevo.".into(),
            usable: false,
            tone: StatusTone::Danger,
        },
        SignalDiagnosis::Saturated => EvaluationSummary {
            headline: format!(
                "Señal saturada · nivel {:.4} · pico {:.2} · endpoint {endpoint_name}",
                stats.mean_abs, stats.peak
            ),
            detail: if trimmed.is_empty() {
                "Señal saturada: bajá la ganancia del micrófono. No se reconocieron palabras.".into()
            } else {
                trimmed.to_string()
            },
            usable: true,
            tone: StatusTone::Danger,
        },
        SignalDiagnosis::Low => EvaluationSummary {
            headline: format!(
                "Señal baja · nivel {:.4} · RMS {:.4} · endpoint {endpoint_name}",
                stats.mean_abs, stats.rms
            ),
            detail: if trimmed.is_empty() {
                "Señal baja: acercate al micrófono o subí el volumen. No se reconocieron palabras.".into()
            } else {
                trimmed.to_string()
            },
            usable: true,
            tone: StatusTone::Warn,
        },
        SignalDiagnosis::Ok => EvaluationSummary {
            headline: format!(
                "Señal recibida · nivel {:.4} · endpoint {endpoint_name}",
                stats.mean_abs
            ),
            detail: if trimmed.is_empty() {
                "No se reconocieron palabras.".into()
            } else {
                trimmed.to_string()
            },
            usable: true,
            tone: if trimmed.is_empty() {
                StatusTone::Danger
            } else {
                StatusTone::Ok
            },
        },
    }
}

#[cfg(test)]
mod tests {
    use std::f32::consts::TAU;

    use super::*;

    fn sine_samples(amplitude: f32, secs: f32) -> Vec<i16> {
        let count = (16_000.0 * secs) as usize;
        (0..count)
            .map(|i| {
                let s = (TAU * 440.0 * (i as f32) / 16_000.0).sin() * amplitude;
                (s.clamp(-1.0, 1.0) * 32_767.0).round() as i16
            })
            .collect()
    }

    #[test]
    fn silent_samples_fail_audible_threshold_and_disable_use() {
        let silence = vec![0i16; 80_000];
        let stats = compute_level_stats(&silence);
        assert_eq!(stats.mean_abs, 0.0);
        assert_eq!(stats.rms, 0.0);
        assert_eq!(stats.peak, 0.0);
        assert_eq!(diagnose_live_level(stats), LiveLevelState::Silent);
        let eval = evaluate_recording(stats, 5.0, 5.0, "Mic USB", "");
        assert!(!eval.usable);
        assert_eq!(eval.tone, StatusTone::Warn);
        assert!(eval.headline.contains("no entró señal"));
    }

    #[test]
    fn low_signal_is_classified_as_low_not_silent() {
        let quiet = sine_samples(0.008, 5.0);
        let stats = compute_level_stats(&quiet);
        assert!(stats.mean_abs >= AUDIBLE_LEVEL);
        assert!(stats.rms < LOW_SIGNAL_RMS);
        assert_eq!(diagnose_live_level(stats), LiveLevelState::Low);
        let eval = evaluate_recording(stats, 5.0, 5.0, "Mic USB", "hola");
        assert!(eval.usable);
        assert_eq!(eval.tone, StatusTone::Warn);
        assert!(eval.headline.contains("Señal baja"));
        assert_eq!(eval.detail, "hola");
    }

    #[test]
    fn normal_signal_is_classified_as_ok_with_transcription() {
        let normal = sine_samples(0.25, 5.0);
        let stats = compute_level_stats(&normal);
        assert_eq!(diagnose_live_level(stats), LiveLevelState::Ok);
        assert_eq!(diagnose_recording(stats, 5.0, 5.0), SignalDiagnosis::Ok);
        let eval = evaluate_recording(stats, 5.0, 5.0, "Mic USB", "hola probando");
        assert!(eval.usable);
        assert_eq!(eval.tone, StatusTone::Ok);
        assert!(eval.headline.contains("Señal recibida"));
        assert_eq!(eval.detail, "hola probando");
    }

    #[test]
    fn clipped_signal_is_classified_as_saturated() {
        let clipped = sine_samples(1.0, 5.0);
        let stats = compute_level_stats(&clipped);
        assert!(stats.peak >= CLIPPING_PEAK);
        assert_eq!(diagnose_live_level(stats), LiveLevelState::Saturated);
        let eval = evaluate_recording(stats, 5.0, 5.0, "Mic USB", "hola");
        assert!(eval.usable);
        assert_eq!(eval.tone, StatusTone::Danger);
        assert!(eval.headline.contains("Señal saturada"));
    }

    #[test]
    fn partial_capture_overrides_audible_signal_and_disables_use() {
        let short = sine_samples(0.4, 0.5);
        let stats = compute_level_stats(&short);
        assert!(is_partial_capture(0.5, 5.0));
        let eval = evaluate_recording(stats, 0.5, 5.0, "Mic USB", "hola");
        assert!(!eval.usable);
        assert_eq!(eval.tone, StatusTone::Danger);
        assert!(eval.headline.contains("Grabación incompleta"));
    }

    #[test]
    fn meter_fill_matches_python_scale_and_clamps() {
        assert_eq!(meter_fill(0.0), 0.0);
        assert!((meter_fill(0.125) - 0.5).abs() < 1e-6);
        assert_eq!(meter_fill(0.5), 1.0);
        assert_eq!(meter_fill(1.0), 1.0);
    }
}
