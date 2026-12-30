//! Numeric stage intervals sent only to this launcher's local timing buffer.
use std::cell::RefCell;
use std::sync::{Mutex, OnceLock};
use std::sync::atomic::{AtomicU64, Ordering};
use std::ffi::c_void;

const CAPACITY: usize = 8192;
const STRIDE: usize = 32;
const HEADER: usize = 8;
const SIZE: usize = (HEADER + CAPACITY * STRIDE) * 8;

#[link(name = "kernel32")]
unsafe extern "system" {
    fn OpenFileMappingW(access: u32, inherit: i32, name: *const u16) -> *mut c_void;
    fn MapViewOfFile(handle: *mut c_void, access: u32, high: u32, low: u32, size: usize) -> *mut c_void;
    fn CloseHandle(handle: *mut c_void) -> i32;
    fn QueryPerformanceCounter(value: *mut i64) -> i32;
}

/// Timestamp in the same clock as DXGI and the launcher.
pub fn tick() -> u64 {
    let mut time = 0i64;
    unsafe { QueryPerformanceCounter(&mut time); }
    time as u64
}

struct Buffer {
    data: &'static [AtomicU64],
    writing: Mutex<()>,
}
impl Buffer {
    fn connect() -> Option<Self> {
        let key = std::env::var("LOOM_TIMES_RUN").ok()?;
        if key.len() != 32 || !key.bytes().all(|c| c.is_ascii_hexdigit()) {return None;}
        let name: Vec<u16> = format!("Local\\LoomTrace-{key}G\0").encode_utf16().collect();
        // One mapping per UI process, owned until process exit. Its slots are
        // aligned words, never pointers or references supplied by the other side.
        let data = unsafe {
            let f = OpenFileMappingW(2, 0, name.as_ptr());
            if f.is_null() {return None;}
            let ptr = MapViewOfFile(f, 2, 0, 0, SIZE);
            CloseHandle(f);
            if ptr.is_null() {return None;}
            std::slice::from_raw_parts(ptr.cast::<AtomicU64>(), SIZE / 8)
        };
        if data[3].load(Ordering::Acquire) != 0x51544636 {return None;}
        data[2].store(u64::from(std::process::id()),Ordering::Release);
        Some(Self {data, writing: Mutex::new(())})
    }
    fn publish(&self, values: &[u64;31]) {
        let data = self.data;
        let Ok(_guard) = self.writing.try_lock() else {
            data[1].fetch_add(1,Ordering::Relaxed);
            return;
        };
        let prev=data[0].load(Ordering::Acquire);
        let seq=prev.wrapping_add(1);
        let base=HEADER + (prev as usize % CAPACITY) * STRIDE;
        // The reader checks the version both before and after the copy.
        data[base].swap(0,Ordering::AcqRel);
        for (i,&v) in values.iter().enumerate() {
            data[base+1+i].store(v,Ordering::Relaxed);
        }
        data[base].store(seq,Ordering::Release);
        data[0].store(seq,Ordering::Release);
    }
}
fn buffer() -> Option<&'static Buffer> {
    static DATA: OnceLock<Option<Buffer>>=OnceLock::new();
    DATA.get_or_init(Buffer::connect).as_ref().filter(|v| v.data[3].load(Ordering::Relaxed)==0x51544636)
}

#[derive(Default)]
struct Sample {
    level: usize,
    stack: [usize;32],
    last: u64,
    row: [u64;31],
}
thread_local! { static LOCAL: RefCell<Sample> = RefCell::new(Sample::default()); }
impl Sample {
    fn account(&mut self, now:u64) {
        if self.level>0 && self.level<=32 {
            self.row[3+self.stack[self.level-1]]+=now.saturating_sub(self.last);
        }
        self.last=now;
    }
}
pub(crate) fn enter(stage:usize) {
    if buffer().is_none() {return;}
    let _=LOCAL.try_with(|cell| {
        let Ok(mut s)=cell.try_borrow_mut() else {return;};
        let now=tick();
        let k=s.level;
        if k==0 {
            s.row=[0;31];s.row[0]=now;s.row[2]=stage as u64;
        }
        s.account(now);
        if k<32 {s.stack[k]=stage.min(6);} else {s.row[22]|=256;}
        if stage==2 {s.row[26]+=1;}
        s.level+=1;
        s.row[27]=s.row[27].max((k+1) as u64);
    });
}
pub(crate) fn leave() {
    let Some(b)=buffer() else {return;};
    let _=LOCAL.try_with(|cell| {
        let Ok(mut s)=cell.try_borrow_mut() else {return;};
        if s.level==0 {return;}
        let now=tick();
        s.account(now);
        s.level-=1;
        if s.level==0 {
            s.row[1]=now;
            b.publish(&s.row);
        }
    });
}
/// Attach diagnostic dimensions and counters to the current frame.
pub fn point(update:impl FnOnce(&mut [u64;31])) {
    let Some(b)=buffer() else {return;};
    let _=LOCAL.try_with(|cell| {
        let Ok(mut s)=cell.try_borrow_mut() else {return;};
        if s.level==0 {
            let mut values=[0;31];let now=tick();
            values[0]=now;values[1]=now;values[2]=7;
            update(&mut values);
            b.publish(&values);
        } else {
            update(&mut s.row);
        }
    });
}