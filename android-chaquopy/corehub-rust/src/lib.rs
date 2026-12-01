use jni::objects::{JClass, JString};
use jni::sys::jstring;
use jni::JNIEnv;
use opentele2_core::crypto::AuthKey;
use opentele2_core::tdata::TData;
use opentele2_core::tdata::account::Account;
use serde::Deserialize;
use serde_json::{json, Value};
use std::path::Path;

#[derive(Deserialize)]
struct WriteRequest {
    out_dir: String,
    #[serde(default)]
    passcode: String,
    #[serde(default)]
    active_index: Option<i32>,
    accounts: Vec<AccountInput>,
}

#[derive(Deserialize)]
struct AccountInput {
    user_id: u64,
    main_dc: i32,
    keys: Vec<KeyInput>,
}

#[derive(Deserialize)]
struct KeyInput {
    dc: i32,
    key: String,
}

#[derive(Deserialize)]
struct ReadRequest {
    dir: String,
    #[serde(default)]
    passcode: String,
}

fn import_account(index: usize, input: AccountInput) -> Result<Account, String> {
    let mut keys = Vec::with_capacity(input.keys.len());
    for item in input.keys {
        let raw = hex::decode(item.key.trim()).map_err(|e| format!("auth key hex: {e}"))?;
        let key = AuthKey::from_slice(&raw).map_err(|e| format!("auth key: {e}"))?;
        keys.push((item.dc, key));
    }
    Account::new(index as i32, input.user_id, input.main_dc, keys)
        .map_err(|e| format!("account {index}: {e}"))
}

fn write_tdata(request: WriteRequest) -> Result<Value, String> {
    if request.accounts.is_empty() {
        return Err("accounts are empty".to_string());
    }
    if request.accounts.len() > TData::MAX_ACCOUNTS {
        return Err(format!("too many accounts: {}", request.accounts.len()));
    }
    let out = Path::new(&request.out_dir);
    std::fs::create_dir_all(out).map_err(|e| format!("create out dir: {e}"))?;
    let accounts = request
        .accounts
        .into_iter()
        .enumerate()
        .map(|(index, account)| import_account(index, account))
        .collect::<Result<Vec<_>, _>>()?;
    let mut tdata = TData::new(
        accounts,
        request.passcode.as_bytes(),
        false,
        &mut |buf| {
            if getrandom::fill(buf).is_err() {
                buf.fill(0);
            }
        },
    )
    .map_err(|e| format!("create tdata: {e}"))?;
    if let Some(index) = request.active_index {
        tdata.active_index = index;
    }
    tdata
        .save_random(out)
        .map_err(|e| format!("save tdata: {e}"))?;
    Ok(json!({
        "ok": true,
        "accounts": tdata.accounts.len(),
        "active_index": tdata.active_index,
        "out_dir": request.out_dir,
    }))
}

fn read_tdata(request: ReadRequest) -> Result<Value, String> {
    let dir = Path::new(&request.dir);
    let tdata = TData::load(dir, request.passcode.as_bytes(), None)
        .map_err(|e| format!("load tdata: {e}"))?;
    let accounts = tdata
        .accounts
        .iter()
        .map(|account| {
            let keys = account
                .keys
                .iter()
                .map(|(dc, key)| {
                    json!({
                        "dc": dc,
                        "key": hex::encode(key.as_bytes()),
                    })
                })
                .collect::<Vec<_>>();
            json!({
                "index": account.index,
                "user_id": account.user_id,
                "main_dc": account.main_dc,
                "auth_key": account.auth_key().map(|key| hex::encode(key.as_bytes())),
                "keys": keys,
            })
        })
        .collect::<Vec<_>>();
    Ok(json!({
        "ok": true,
        "accounts": accounts,
        "active_index": tdata.active_index,
    }))
}

fn respond(env: &mut JNIEnv, value: Value) -> jstring {
    match env.new_string(value.to_string()) {
        Ok(text) => text.into_raw(),
        Err(_) => std::ptr::null_mut(),
    }
}

fn read_arg(env: &mut JNIEnv, value: JString) -> Result<String, String> {
    env.get_string(&value)
        .map(|text| text.into())
        .map_err(|e| format!("request string: {e}"))
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_tufajd_holdersfera_corehub_NativeCore_nativeWriteTdata(
    mut env: JNIEnv,
    _class: JClass,
    request: JString,
) -> jstring {
    let parsed = read_arg(&mut env, request);
    let result = match parsed {
        Ok(text) => std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            serde_json::from_str::<WriteRequest>(&text)
                .map_err(|e| format!("request json: {e}"))
                .and_then(write_tdata)
        })),
        Err(error) => Ok(Err(error)),
    };
    let value = match result {
        Ok(Ok(value)) => value,
        Ok(Err(error)) => json!({"ok": false, "error": error}),
        Err(_) => json!({"ok": false, "error": "native panic"}),
    };
    respond(&mut env, value)
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_tufajd_holdersfera_corehub_NativeCore_nativeReadTdata(
    mut env: JNIEnv,
    _class: JClass,
    request: JString,
) -> jstring {
    let parsed = read_arg(&mut env, request);
    let result = match parsed {
        Ok(text) => std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            serde_json::from_str::<ReadRequest>(&text)
                .map_err(|e| format!("request json: {e}"))
                .and_then(read_tdata)
        })),
        Err(error) => Ok(Err(error)),
    };
    let value = match result {
        Ok(Ok(value)) => value,
        Ok(Err(error)) => json!({"ok": false, "error": error}),
        Err(_) => json!({"ok": false, "error": "native panic"}),
    };
    respond(&mut env, value)
}

#[unsafe(no_mangle)]
pub extern "system" fn Java_com_tufajd_holdersfera_corehub_NativeCore_nativeVersion(
    mut env: JNIEnv,
    _class: JClass,
) -> jstring {
    respond(
        &mut env,
        json!({
            "ok": true,
            "version": "opentele2-core 2.0.0",
            "jni": env!("CARGO_PKG_VERSION"),
        }),
    )
}
