//! `fmn SCORE.fmn [--out SCORE.musicxml] [--check]`: compiles a hand
//! transcription to MusicXML, or says in one line which bar it refuses and why.
#![forbid(unsafe_code)]
#![allow(dead_code)]

mod transcribe;

use std::path::PathBuf;
use std::process::ExitCode;

fn main() -> ExitCode {
    let mut input = None;
    let mut out = None;
    let mut check = false;
    let mut args = std::env::args().skip(1);
    while let Some(a) = args.next() {
        match a.as_str() {
            "--out" => out = args.next().map(PathBuf::from),
            "--check" => check = true,
            "transcribe" => {}
            _ => input = Some(PathBuf::from(a)),
        }
    }
    let Some(input) = input else {
        eprintln!("usage: fmn SCORE.fmn [--out SCORE.musicxml] [--check]");
        return ExitCode::from(2);
    };
    let text = match std::fs::read_to_string(&input) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("error: reading {}: {e}", input.display());
            return ExitCode::FAILURE;
        }
    };
    match transcribe::compile(&text) {
        Ok(c) => {
            for w in &c.warnings {
                eprintln!("warning: {w}");
            }
            let out = out.unwrap_or_else(|| input.with_extension("musicxml"));
            if !check {
                if let Err(e) = std::fs::write(&out, &c.musicxml) {
                    eprintln!("error: writing {}: {e}", out.display());
                    return ExitCode::FAILURE;
                }
            }
            println!(
                "{}: {} bars, {} notes, {} syllables",
                out.display(),
                c.bars,
                c.notes,
                c.syllables
            );
            ExitCode::SUCCESS
        }
        Err(e) => {
            eprintln!("error: compiling {}: {e:#}", input.display());
            ExitCode::FAILURE
        }
    }
}
