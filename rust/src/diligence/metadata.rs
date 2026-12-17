use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use regex::Regex;

use super::{BASE, CELL, Event, Outcome};

pub fn scan_folder(folder: &Path) -> io::Result<Vec<Event>> {
    let paths = fs::read_dir(folder)?
        .map(|entry| entry.map(|entry| entry.path()))
        .collect::<io::Result<Vec<_>>>()?;
    load_paths(paths)
}

pub fn load_paths(mut paths: Vec<PathBuf>) -> io::Result<Vec<Event>> {
    paths.sort_unstable();
    paths.dedup();
    let mut events = paths.into_iter().filter(|path| {
        path.is_file()
            && path.file_name().and_then(|s| s.to_str()).is_some_and(|s| s.to_ascii_uppercase().starts_with("B-"))
            && path.extension().and_then(|s| s.to_str()).is_some_and(|ext| ext.eq_ignore_ascii_case("wav") || ext.eq_ignore_ascii_case("mp3"))
    }).map(load_event).collect::<io::Result<Vec<_>>>()?;
    events.sort_by_cached_key(|event| (
        date(&event.base[3]).or_else(|| filename_date(&event.path)),
        event.filename().to_lowercase(),
    ));
    Ok(events)
}

fn load_event(path: PathBuf) -> io::Result<Event> {
    let sidecar = path.with_extension("txt");
    let bytes = match fs::read(&sidecar) {
        Ok(bytes) => Some(bytes),
        Err(err) if err.kind() == io::ErrorKind::NotFound => None,
        Err(err) => return Err(io::Error::new(err.kind(), format!("{}: {err}", sidecar.display()))),
    };
    let mut event = Event {
        path, base: Default::default(), cell: None, has_sidecar: bytes.is_some(),
        duration: 0.0, outcome: Outcome::Negative, names: Default::default(),
        transcript: String::new(), turns: Vec::new(),
    };
    if let Some(bytes) = bytes {
        let text = match std::str::from_utf8(&bytes) {
            Ok(text) => std::borrow::Cow::Borrowed(text.trim_start_matches('\u{feff}')),
            Err(_) => encoding_rs::WINDOWS_1252.decode_without_bom_handling(&bytes).0,
        };
        for line in text.lines().map(str::trim) {
            if line.trim_end_matches(':').trim().eq_ignore_ascii_case("datos de la celda") {
                event.cell.get_or_insert_with(Default::default);
                continue;
            }
            if let Some((key, value)) = line.split_once(':') {
                let (keys, fields): (&[&str], &mut [String]) = match &mut event.cell {
                    Some(cell) => (&CELL, cell),
                    None => (&BASE, &mut event.base),
                };
                if let Some(index) = keys.iter().position(|&candidate| candidate == key.trim()) {
                    fields[index] = value.trim().to_owned();
                }
            }
        }
    }
    if let (Some(start), Some(end)) = (date(&event.base[3]), date(&event.base[4])) {
        event.duration = (end - start) as f64;
        if event.duration > 20.0 {
            event.outcome = Outcome::Transcribe;
        }
    }
    Ok(event)
}

pub(super) fn date(text: &str) -> Option<i64> {
    static DATE: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"^(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{1,2}):(\d{1,2})$").unwrap());
    let captures = DATE.captures(text)?;
    let get = |i: usize| captures[i].parse().ok();
    datetime(get(3)?, get(2)?, get(1)?, get(4)?, get(5)?, get(6)?)
}

pub(super) fn filename_date(path: &Path) -> Option<i64> {
    static NAME: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"(?i)^B-.+-(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})(\d{2})-[^.]+$").unwrap());
    let captures = NAME.captures(path.file_stem()?.to_str()?)?;
    let get = |i: usize| captures[i].parse().ok();
    datetime(get(1)?, get(2)?, get(3)?, get(4)?, get(5)?, get(6)?)
}

fn datetime(year: i64, month: i64, day: i64, hour: i64, min: i64, sec: i64) -> Option<i64> {
    let month = usize::try_from(month).ok()?;
    let leap = year % 4 == 0 && (year % 100 != 0 || year % 400 == 0);
    let lengths = [31, if leap { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if year == 0 || !(1..=12).contains(&month) || !(1..=lengths[month - 1]).contains(&day)
        || hour > 23 || min > 59 || sec > 59 {
        return None;
    }
    let y = year - 1;
    let days = 365 * y + y / 4 - y / 100 + y / 400 + lengths[..month - 1].iter().sum::<i64>() + day - 1;
    Some(((days * 24 + hour) * 60 + min) * 60 + sec)
}
