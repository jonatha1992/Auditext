//! Enumeración y selección de dispositivos de entrada y loopback en Windows.

use std::collections::HashSet;
use std::os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle};
use std::path::Path;
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};
use wasapi::{DeviceEnumerator, Direction, SessionState, deinitialize, initialize_mta};
use windows::Wdk::System::SystemServices::RtlGetVersion;
use windows::Win32::Foundation::HANDLE;
use windows::Win32::System::SystemInformation::OSVERSIONINFOW;
use windows::Win32::System::Threading::{
    OpenProcess, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION, QueryFullProcessImageNameW,
};
use windows::core::PWSTR;

#[derive(Clone, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Source {
    #[default]
    Default,
    Device { id: String, name: String },
    Application {
        exe: String,
        #[serde(skip)]
        pid: u32,
    },
}

#[derive(Clone, Debug, Default)]
pub struct AudioPicker(pub Arc<Mutex<AudioChoices>>);

#[derive(Debug)]
pub struct AudioChoices {
    pub selected: Source,
    pub available: Arc<[Source]>,
}

impl Default for AudioChoices {
    fn default() -> Self {
        Self { selected: Source::Default, available: Arc::from([Source::Default]) }
    }
}

impl Source {
    pub fn label(&self) -> &str {
        match self {
            Self::Default => "Salida predeterminada",
            Self::Device { name, .. } => name,
            Self::Application { exe, .. } => Path::new(exe).file_stem().and_then(|s| s.to_str()).unwrap_or(exe),
        }
    }

    pub fn restore(&self) -> Result<Self, String> {
        let Self::Application { exe, .. } = self else {
            return Ok(self.clone());
        };
        let available = discover()?;
        matching_application(exe, &available)
            .cloned()
            .ok_or_else(|| format!("{} no tiene una sesión de audio activa.", self.label()))
    }
}

fn matching_application<'a>(exe: &str, sources: &'a [Source]) -> Option<&'a Source> {
    sources.iter().find(|source| matches!(source, Source::Application { exe: path, .. } if path.eq_ignore_ascii_case(exe)))
}

pub(super) struct Com;

impl Com {
    pub fn enter() -> Result<Self, String> {
        initialize_mta().ok().map_err(|err| format!("No se pudo iniciar WASAPI: {err}"))?;
        Ok(Self)
    }
}

impl Drop for Com {
    fn drop(&mut self) {
        // enter obtuvo una referencia COM en este mismo hilo.
        unsafe { deinitialize() };
    }
}

pub fn discover() -> Result<Vec<Source>, String> {
    let _com = Com::enter()?;
    let outputs = DeviceEnumerator::new()
        .and_then(|enumerator| enumerator.get_device_collection(Direction::Render))
        .map_err(|err| format!("No se pudieron listar las salidas de audio: {err}"))?;
    let with_apps = process_loopback_supported();
    let mut devices = Vec::new();
    let mut applications = Vec::new();
    let mut seen_pids = HashSet::new();
    for device in &outputs {
        let Ok(device) = device else {
            continue;
        };
        if let (Ok(id), Ok(name)) = (device.get_id(), device.get_friendlyname()) {
            devices.push(Source::Device { id, name });
        }
        if with_apps
            && let Ok(sessions) = device.get_iaudiosessionmanager().and_then(|m| m.get_audiosessionenumerator())
        {
            for session in (&sessions).into_iter().flatten() {
                if matches!(session.get_state(), Ok(SessionState::Active))
                    && let Ok(pid) = session.get_process_id()
                    && pid != 0 && pid != std::process::id()
                    && seen_pids.insert(pid)
                    && let Some(exe) = executable(pid)
                {
                    applications.push(Source::Application { exe, pid });
                }
            }
        }
    }
    Ok(ordered_sources(devices, applications))
}

fn ordered_sources(mut devices: Vec<Source>, mut apps: Vec<Source>) -> Vec<Source> {
    devices.sort_by(|a, b| a.label().cmp(b.label()));
    apps.sort_by(|a, b| (a.label(), app_pid(a)).cmp(&(b.label(), app_pid(b))));
    std::iter::once(Source::Default).chain(devices).chain(apps).collect()
}

fn app_pid(source: &Source) -> u32 {
    match source {
        Source::Application { pid, .. } => *pid,
        _ => 0,
    }
}

fn process_loopback_supported() -> bool {
    let mut version = OSVERSIONINFOW {
        dwOSVersionInfoSize: size_of::<OSVERSIONINFOW>() as u32,
        ..Default::default()
    };
    // Microsoft documenta el loopback virtual desde la compilación 20348.
    unsafe { RtlGetVersion(&mut version).is_ok() && version.dwBuildNumber >= 20348 }
}

pub(super) fn executable(pid: u32) -> Option<String> {
    let process = unsafe {
        let handle = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid).ok()?;
        OwnedHandle::from_raw_handle(handle.0)
    };
    let mut path = [0u16; 1024];
    let mut len = path.len() as u32;
    unsafe {
        QueryFullProcessImageNameW(HANDLE(process.as_raw_handle()), PROCESS_NAME_WIN32, PWSTR(path.as_mut_ptr()), &mut len).ok()?;
    }
    Some(String::from_utf16_lossy(&path[..len as usize]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_first_then_devices_then_apps_and_restore_uses_executable() {
        let speaker = Source::Device { id: "d1".into(), name: "Altavoces".into() };
        let headset = Source::Device { id: "d2".into(), name: "Auriculares".into() };
        let exe = r"C:\Chrome\chrome.exe".to_string();
        let first = Source::Application { exe: exe.clone(), pid: 2 };
        let second = Source::Application { exe, pid: 3 };
        let sources = ordered_sources(vec![headset.clone(), speaker.clone()], vec![second.clone(), first.clone()]);
        assert_eq!(sources, [Source::Default, speaker, headset, first.clone(), second]);
        assert_eq!(matching_application(r"c:\chrome\chrome.exe", &sources), Some(&first));
        assert_eq!(matching_application(r"c:\different\chrome.exe", &sources), None);
    }
}
