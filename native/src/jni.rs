//! The JNI boundary, for class `app.autodex.Native` (android/src/Offline.kt).
//!
//! Declared by hand: only ten JNIEnv functions are used, each called through its slot in the JNINativeInterface table.
//! The slots are fixed by the JNI specification (the same on Android's ART) and were checked against the JDK's jni.h;
//! native/test-jvm.sh exercises every one of them on a real JVM.
//!
//! Handles are keys in a registry, never pointers: a stale, repeated or invented handle is an error, not undefined
//! behaviour, and `close` during an `identify` on another thread waits for nothing and frees the model once both are done.
//!
//! Errors and Rust panics never cross the boundary: they become an IllegalStateException in Java. Not recoverable, and
//! not claimed to be: allocation failure (Rust aborts the process), stack overflow, and memory faults in native code.
//! Inputs are bounded before allocating (4 photos of at most 8 MB, decode limits in autodex-core), so allocation failure
//! needs the device to be out of memory already.
use crate::{ABI, Engine, MAX_PHOTOS, photo_fits};
use std::{
    collections::HashMap,
    ffi::{CStr, CString, c_char, c_void},
    panic::{AssertUnwindSafe, catch_unwind},
    path::Path,
    sync::{
        Arc, Mutex, MutexGuard, OnceLock,
        atomic::{AtomicI64, Ordering},
    },
};

type JObject = *mut c_void;
type Raw = *mut *const *const c_void;

const FIND_CLASS: usize = 6;
const THROW_NEW: usize = 14;
const DELETE_LOCAL_REF: usize = 23;
const NEW_STRING_UTF: usize = 167;
const GET_STRING_UTF_CHARS: usize = 169;
const RELEASE_STRING_UTF_CHARS: usize = 170;
const GET_ARRAY_LENGTH: usize = 171;
const GET_OBJECT_ARRAY_ELEMENT: usize = 173;
const GET_BYTE_ARRAY_REGION: usize = 200;
const EXCEPTION_CHECK: usize = 228;

/// A `JNIEnv*`, valid for the duration of one call on its thread.
#[repr(transparent)]
pub struct Env(Raw);

type R<T> = Result<T, String>;

impl Env {
    /// The function in table slot `i`, as type `F`.
    unsafe fn f<F: Copy>(&self, i: usize) -> F {
        unsafe { std::mem::transmute_copy::<*const c_void, F>(&*(*self.0).add(i)) }
    }

    fn pending(&self) -> bool {
        unsafe { self.f::<extern "system" fn(Raw) -> u8>(EXCEPTION_CHECK)(self.0) != 0 }
    }
    fn delete(&self, o: JObject) {
        if !o.is_null() {
            unsafe { self.f::<extern "system" fn(Raw, JObject)>(DELETE_LOCAL_REF)(self.0, o) }
        }
    }

    fn throw(&self, msg: &str) {
        if self.pending() {
            return;
        }
        unsafe {
            let cls = self.f::<extern "system" fn(Raw, *const c_char) -> JObject>(FIND_CLASS)(
                self.0,
                c"java/lang/IllegalStateException".as_ptr(),
            );
            if cls.is_null() {
                return;
            }
            // Modified UTF-8 and C strings: keep it to ASCII without NULs.
            let m =
                CString::new(msg.chars().map(|c| if c.is_ascii() && c != '\0' { c } else { '?' }).collect::<String>())
                    .unwrap_or_default();
            self.f::<extern "system" fn(Raw, JObject, *const c_char) -> i32>(THROW_NEW)(self.0, cls, m.as_ptr());
            self.delete(cls);
        }
    }

    fn string(&self, s: JObject) -> R<String> {
        if s.is_null() {
            return Err("null string".into());
        }
        unsafe {
            let p = self.f::<extern "system" fn(Raw, JObject, *mut u8) -> *const c_char>(GET_STRING_UTF_CHARS)(
                self.0,
                s,
                std::ptr::null_mut(),
            );
            if p.is_null() {
                return Err("out of memory".into());
            }
            let out =
                CStr::from_ptr(p).to_str().map(str::to_owned).map_err(|_| "string is not plain UTF-8".to_string());
            self.f::<extern "system" fn(Raw, JObject, *const c_char)>(RELEASE_STRING_UTF_CHARS)(self.0, s, p);
            out
        }
    }

    fn len(&self, a: JObject) -> R<usize> {
        if a.is_null() {
            return Err("null array".into());
        }
        Ok(unsafe { self.f::<extern "system" fn(Raw, JObject) -> i32>(GET_ARRAY_LENGTH)(self.0, a) }.max(0) as usize)
    }

    fn bytes(&self, a: JObject) -> R<Vec<u8>> {
        let n = self.len(a)?;
        if !photo_fits(n) {
            return Err("photo is empty or larger than 8 MB".into());
        }
        let mut b = vec![0u8; n];
        unsafe {
            self.f::<extern "system" fn(Raw, JObject, i32, i32, *mut u8)>(GET_BYTE_ARRAY_REGION)(
                self.0,
                a,
                0,
                n as i32,
                b.as_mut_ptr(),
            )
        };
        if self.pending() {
            return Err("could not read photo".into());
        }
        Ok(b)
    }

    fn photos(&self, arr: JObject) -> R<Vec<Vec<u8>>> {
        let n = self.len(arr)?;
        if n == 0 || n > MAX_PHOTOS {
            return Err("give 1 to 4 photos".into());
        }
        (0..n)
            .map(|i| {
                let a = unsafe {
                    self.f::<extern "system" fn(Raw, JObject, i32) -> JObject>(GET_OBJECT_ARRAY_ELEMENT)(
                        self.0, arr, i as i32,
                    )
                };
                let b = self.bytes(a);
                self.delete(a);
                b
            })
            .collect()
    }

    fn new_string(&self, s: &str) -> R<JObject> {
        let c = CString::new(s).map_err(|_| "NUL in result")?;
        let o =
            unsafe { self.f::<extern "system" fn(Raw, *const c_char) -> JObject>(NEW_STRING_UTF)(self.0, c.as_ptr()) };
        if o.is_null() { Err("out of memory".into()) } else { Ok(o) }
    }
}

static NEXT: AtomicI64 = AtomicI64::new(1);

fn engines() -> MutexGuard<'static, HashMap<i64, Arc<Engine>>> {
    static M: OnceLock<Mutex<HashMap<i64, Arc<Engine>>>> = OnceLock::new();
    // A panic while holding the lock cannot leave the map half-updated (single insert or remove), so poisoning is ignored.
    M.get_or_init(Default::default).lock().unwrap_or_else(|p| p.into_inner())
}

fn guard<T>(env: &Env, fallback: T, f: impl FnOnce() -> R<T>) -> T {
    match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Ok(v)) => v,
        Ok(Err(m)) => {
            env.throw(&m);
            fallback
        }
        Err(_) => {
            env.throw("native code panicked");
            fallback
        }
    }
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_app_autodex_Native_abi(_env: Env, _cls: JObject) -> i32 {
    ABI
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_app_autodex_Native_open(env: Env, _cls: JObject, dir: JObject, threads: i32) -> i64 {
    guard(&env, 0, || {
        let e = Engine::open(Path::new(&env.string(dir)?), threads.clamp(1, 4) as usize)?;
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        engines().insert(id, Arc::new(e));
        Ok(id)
    })
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_app_autodex_Native_identify(
    env: Env,
    _cls: JObject,
    handle: i64,
    photos: JObject,
) -> JObject {
    guard(&env, std::ptr::null_mut(), || {
        let e = engines().get(&handle).cloned().ok_or("engine is closed")?; // the lock is released here, before inference
        env.new_string(&e.identify(&env.photos(photos)?)?)
    })
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_app_autodex_Native_close(env: Env, _cls: JObject, handle: i64) {
    guard(&env, (), || {
        engines().remove(&handle); // a running identify holds its own reference; unknown handles are ignored
        Ok(())
    })
}
