//! Wrapper sobre Windows SAPI (`ISpeechVoice`) para lectura en voz alta.

use std::sync::atomic::{AtomicBool, Ordering};

use windows::Win32::Foundation::VARIANT_TRUE;
use windows::Win32::Media::Speech::{
    ISpeechVoice, SVSFIsNotXML, SVSFPurgeBeforeSpeak, SVSFlagsAsync, SpVoice, SpeechVoiceSpeakFlags,
};
use windows::Win32::System::Com::{
    CLSCTX_INPROC_SERVER, COINIT_APARTMENTTHREADED, CoCreateInstance, CoInitializeEx,
    CoUninitialize,
};
use windows::core::BSTR;

use super::SpeechBackend;

struct Apartment;

impl Drop for Apartment {
    fn drop(&mut self) {
        // Inicializado y destruido en el mismo hilo; la voz se libera antes que COM.
        unsafe { CoUninitialize() };
    }
}

pub(super) struct SapiBackend {
    voice: ISpeechVoice,
    _apartment: Apartment,
}

impl SapiBackend {
    pub(super) fn new() -> Result<Self, String> {
        unsafe {
            CoInitializeEx(None, COINIT_APARTMENTTHREADED)
                .ok()
                .map_err(|err| format!("No se pudo iniciar el motor de lectura: {err}"))?;
            let apartment = Apartment;
            let choose_voice = || -> windows::core::Result<Option<ISpeechVoice>> {
                let voice: ISpeechVoice = CoCreateInstance(&SpVoice, None, CLSCTX_INPROC_SERVER)?;
                let voices = voice.GetVoices(&BSTR::new(), &BSTR::new())?;
                for i in 0..voices.Count()? {
                    let token = voices.Item(i)?;
                    let languages = token.GetAttribute(&BSTR::from("Language"))?.to_string();
                    if languages.split(';').any(|lcid| {
                        u16::from_str_radix(lcid.trim(), 16).is_ok_and(|id| id & 0x3ff == 0x0a)
                    }) {
                        voice.putref_Voice(&token)?;
                        return Ok(Some(voice));
                    }
                }
                Ok(None)
            };
            let voice = choose_voice()
                .map_err(|err| format!("No se pudo configurar la voz de Windows: {err}"))?
                .ok_or_else(|| "No hay una voz en español instalada en Windows.".to_string())?;
            Ok(Self {
                voice,
                _apartment: apartment,
            })
        }
    }
}

impl SpeechBackend for SapiBackend {
    fn speak(&self, text: &str, cancelled: &AtomicBool) -> Result<(), String> {
        let speak = || -> windows::core::Result<()> {
            // Todas las llamadas usan la voz creada en el apartamento STA de este hilo.
            unsafe {
                if cancelled.load(Ordering::Acquire) {
                    return Ok(());
                }
                let flags = SpeechVoiceSpeakFlags(
                    SVSFlagsAsync.0 | SVSFPurgeBeforeSpeak.0 | SVSFIsNotXML.0,
                );
                self.voice.Speak(&BSTR::from(text), flags)?;
                loop {
                    if cancelled.load(Ordering::Acquire) {
                        self.voice.Speak(&BSTR::new(), flags)?;
                        return Ok(());
                    }
                    if self.voice.WaitUntilDone(30)? == VARIANT_TRUE {
                        return Ok(());
                    }
                }
            }
        };
        speak().map_err(|err| format!("No se pudo leer la respuesta en voz alta: {err}"))
    }
}
