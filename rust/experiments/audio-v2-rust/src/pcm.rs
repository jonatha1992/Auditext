use std::fs::File;
use std::io::{self, Read};
use std::path::Path;
use std::time::Duration;

pub const RATE: u64 = 16_000;
const BLOCK_SAMPLES: usize = 8_000;

pub struct Replay {
    file: File,
    remaining: u64,
    bytes: [u8; BLOCK_SAMPLES * 2],
    samples: [i16; BLOCK_SAMPLES],
}

impl Replay {
    pub fn open(path: &Path) -> io::Result<Self> {
        let file = File::open(path)?;
        let metadata = file.metadata()?;
        let bytes = metadata.len();
        if !metadata.is_file() || bytes == 0 || bytes % 2 != 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "se requiere un archivo PCM s16le no vacío",
            ));
        }
        Ok(Self {
            file,
            remaining: bytes / 2,
            bytes: [0; BLOCK_SAMPLES * 2],
            samples: [0; BLOCK_SAMPLES],
        })
    }

    pub fn next_block(&mut self) -> io::Result<&[i16]> {
        let len = self.remaining.min(BLOCK_SAMPLES as u64) as usize;
        self.file.read_exact(&mut self.bytes[..len * 2])?;
        decode(&self.bytes[..len * 2], &mut self.samples[..len]);
        self.remaining -= len as u64;
        Ok(&self.samples[..len])
    }
}

pub struct StreamReader<R> {
    reader: R,
    carry: Option<u8>,
    bytes: [u8; BLOCK_SAMPLES * 2],
    samples: [i16; BLOCK_SAMPLES],
}

impl<R: Read> StreamReader<R> {
    pub fn new(reader: R) -> Self {
        Self {
            reader,
            carry: None,
            bytes: [0; BLOCK_SAMPLES * 2],
            samples: [0; BLOCK_SAMPLES],
        }
    }

    pub fn next_block(&mut self) -> io::Result<&[i16]> {
        loop {
            let offset = usize::from(self.carry.is_some());
            if let Some(byte) = self.carry.take() {
                self.bytes[0] = byte;
            }
            let read = self.reader.read(&mut self.bytes[offset..])?;
            if read == 0 {
                return Ok(&[]);
            }
            let total = offset + read;
            if total < 2 {
                self.carry = Some(self.bytes[0]);
                continue;
            }
            let sample_count = total / 2;
            if total % 2 == 1 {
                self.carry = Some(self.bytes[total - 1]);
            }
            decode(
                &self.bytes[..sample_count * 2],
                &mut self.samples[..sample_count],
            );
            return Ok(&self.samples[..sample_count]);
        }
    }
}

fn decode(bytes: &[u8], dest: &mut [i16]) {
    for (sample, bytes) in dest.iter_mut().zip(bytes.chunks_exact(2)) {
        *sample = i16::from_le_bytes([bytes[0], bytes[1]]);
    }
}

pub fn captured_at(samples: u64) -> Duration {
    Duration::new(
        samples / RATE,
        ((samples % RATE) * (1_000_000_000 / RATE)) as u32,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn signed_little_endian_pcm() {
        let mut samples = [0; 4];
        decode(&[0, 128, 255, 255, 0x34, 0x12, 255, 127], &mut samples);
        assert_eq!(samples, [i16::MIN, -1, 0x1234, i16::MAX]);
    }

    #[test]
    fn timing_uses_samples_including_partial_block() {
        assert_eq!(captured_at(8_000), Duration::from_millis(500));
        assert_eq!(captured_at(16_001), Duration::from_nanos(1_000_062_500));
    }

    struct ChunkedReader<'a> {
        chunks: &'a [&'a [u8]],
        index: usize,
    }

    impl Read for ChunkedReader<'_> {
        fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
            let Some(chunk) = self.chunks.get(self.index) else {
                return Ok(0);
            };
            self.index += 1;
            let len = chunk.len().min(buf.len());
            buf[..len].copy_from_slice(&chunk[..len]);
            Ok(len)
        }
    }

    #[test]
    fn stream_reader_handles_odd_chunk_boundaries_and_eof() {
        let chunks: &[&[u8]] = &[&[0x00], &[0x80, 0xFF], &[0xFF, 0x34, 0x12, 0xFF, 0x7F]];
        let mut stream = StreamReader::new(ChunkedReader { chunks, index: 0 });
        let mut decoded = Vec::new();
        loop {
            let block = stream.next_block().unwrap();
            if block.is_empty() {
                break;
            }
            decoded.extend_from_slice(block);
        }
        assert_eq!(decoded, [i16::MIN, -1, 0x1234, i16::MAX]);
    }
}
