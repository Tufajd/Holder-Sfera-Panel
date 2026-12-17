//! Holder Sfera native helper.
//!
//! Быстрые операции, которые на JVM дороже: потоковый SHA-256, обход хранилища,
//! разбор центрального каталога .holder-архива. Без внешних crate'ов — собирается офлайн.
//!
//! Использование:
//!   holder-helper version
//!   holder-helper hash <file>
//!   holder-helper du <dir>
//!   holder-helper zipinfo <archive>

use std::env;
use std::fs::{self, File};
use std::io::{self, Read, Seek, SeekFrom};
use std::path::Path;

const K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

struct Sha256 {
    state: [u32; 8],
    buf: [u8; 64],
    buf_len: usize,
    total: u64,
}

impl Sha256 {
    fn new() -> Self {
        Sha256 {
            state: [
                0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
                0x5be0cd19,
            ],
            buf: [0u8; 64],
            buf_len: 0,
            total: 0,
        }
    }

    fn compress(&mut self, block: &[u8]) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                block[i * 4],
                block[i * 4 + 1],
                block[i * 4 + 2],
                block[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let mut a = self.state[0];
        let mut b = self.state[1];
        let mut c = self.state[2];
        let mut d = self.state[3];
        let mut e = self.state[4];
        let mut f = self.state[5];
        let mut g = self.state[6];
        let mut h = self.state[7];

        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = h
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            h = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }

        self.state[0] = self.state[0].wrapping_add(a);
        self.state[1] = self.state[1].wrapping_add(b);
        self.state[2] = self.state[2].wrapping_add(c);
        self.state[3] = self.state[3].wrapping_add(d);
        self.state[4] = self.state[4].wrapping_add(e);
        self.state[5] = self.state[5].wrapping_add(f);
        self.state[6] = self.state[6].wrapping_add(g);
        self.state[7] = self.state[7].wrapping_add(h);
    }

    fn update(&mut self, mut data: &[u8]) {
        self.total += data.len() as u64;
        if self.buf_len > 0 {
            let need = 64 - self.buf_len;
            let take = need.min(data.len());
            self.buf[self.buf_len..self.buf_len + take].copy_from_slice(&data[..take]);
            self.buf_len += take;
            data = &data[take..];
            if self.buf_len == 64 {
                let block = self.buf;
                self.compress(&block);
                self.buf_len = 0;
            }
        }
        while data.len() >= 64 {
            self.compress(&data[..64]);
            data = &data[64..];
        }
        if !data.is_empty() {
            self.buf[..data.len()].copy_from_slice(data);
            self.buf_len = data.len();
        }
    }

    fn finalize(mut self) -> [u8; 32] {
        let bits = self.total.wrapping_mul(8);
        self.update(&[0x80]);
        while self.buf_len != 56 {
            self.update(&[0x00]);
        }
        let mut tail = [0u8; 8];
        tail.copy_from_slice(&bits.to_be_bytes());
        self.buf[56..64].copy_from_slice(&tail);
        let block = self.buf;
        self.compress(&block);
        let mut out = [0u8; 32];
        for i in 0..8 {
            out[i * 4..i * 4 + 4].copy_from_slice(&self.state[i].to_be_bytes());
        }
        out
    }
}

fn hex(bytes: &[u8]) -> String {
    const H: &[u8; 16] = b"0123456789abcdef";
    let mut s = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        s.push(H[(b >> 4) as usize] as char);
        s.push(H[(b & 0x0F) as usize] as char);
    }
    s
}

fn hash_file(path: &str) -> io::Result<(String, u64)> {
    let mut file = File::open(path)?;
    let mut hasher = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut size: u64 = 0;
    loop {
        let n = file.read(&mut buf)?;
        if n == 0 {
            break;
        }
        size += n as u64;
        hasher.update(&buf[..n]);
    }
    Ok((hex(&hasher.finalize()), size))
}

struct Usage {
    files: u64,
    bytes: u64,
    dirs: u64,
}

fn walk(dir: &Path, acc: &mut Usage) {
    let entries = match fs::read_dir(dir) {
        Ok(e) => e,
        Err(_) => return,
    };
    for entry in entries.flatten() {
        let meta = match entry.metadata() {
            Ok(m) => m,
            Err(_) => continue,
        };
        // Ярлыки и junction-точки не раскрываем: циклы и чужие диски не нужны.
        let ft = meta.file_type();
        if ft.is_symlink() {
            continue;
        }
        if ft.is_dir() {
            acc.dirs += 1;
            walk(&entry.path(), acc);
        } else if ft.is_file() {
            acc.files += 1;
            acc.bytes += meta.len();
        }
    }
}

fn zip_info(path: &str) -> io::Result<(u16, u64, u64)> {
    let mut file = File::open(path)?;
    let len = file.metadata()?.len();
    if len < 22 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "файл слишком мал"));
    }
    let tail_len = len.min(66_000);
    file.seek(SeekFrom::End(-(tail_len as i64)))?;
    let mut tail = vec![0u8; tail_len as usize];
    file.read_exact(&mut tail)?;

    let mut eocd: Option<usize> = None;
    let mut i = tail.len().saturating_sub(22);
    loop {
        if tail[i] == 0x50 && tail[i + 1] == 0x4b && tail[i + 2] == 0x05 && tail[i + 3] == 0x06 {
            eocd = Some(i);
            break;
        }
        if i == 0 {
            break;
        }
        i -= 1;
    }
    let pos = eocd.ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "нет EOCD"))?;
    let entries = u16::from_le_bytes([tail[pos + 10], tail[pos + 11]]);
    let cd_size = u32::from_le_bytes([
        tail[pos + 12],
        tail[pos + 13],
        tail[pos + 14],
        tail[pos + 15],
    ]) as u64;
    let cd_off = u32::from_le_bytes([
        tail[pos + 16],
        tail[pos + 17],
        tail[pos + 18],
        tail[pos + 19],
    ]) as u64;
    Ok((entries, cd_size, cd_off))
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("usage: holder-helper <version|hash|du|zipinfo> [path]");
        std::process::exit(2);
    }
    match args[1].as_str() {
        "version" => println!("holder-helper 1.0.0"),
        "hash" => {
            let path = match args.get(2) {
                Some(p) => p,
                None => {
                    eprintln!("hash: нужен путь к файлу");
                    std::process::exit(2);
                }
            };
            match hash_file(path) {
                Ok((sum, size)) => println!("{{\"sha256\":\"{}\",\"bytes\":{}}}", sum, size),
                Err(e) => {
                    eprintln!("hash: {}", e);
                    std::process::exit(1);
                }
            }
        }
        "du" => {
            let path = args.get(2).map(String::as_str).unwrap_or(".");
            let mut acc = Usage { files: 0, bytes: 0, dirs: 0 };
            walk(Path::new(path), &mut acc);
            println!(
                "{{\"files\":{},\"bytes\":{},\"dirs\":{}}}",
                acc.files, acc.bytes, acc.dirs
            );
        }
        "zipinfo" => {
            let path = match args.get(2) {
                Some(p) => p,
                None => {
                    eprintln!("zipinfo: нужен путь к архиву");
                    std::process::exit(2);
                }
            };
            match zip_info(path) {
                Ok((entries, cd_size, cd_off)) => println!(
                    "{{\"entries\":{},\"central_bytes\":{},\"central_offset\":{}}}",
                    entries, cd_size, cd_off
                ),
                Err(e) => {
                    eprintln!("zipinfo: {}", e);
                    std::process::exit(1);
                }
            }
        }
        other => {
            eprintln!("неизвестная команда: {}", other);
            std::process::exit(2);
        }
    }
}
