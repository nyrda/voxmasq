//! The overlay's fonts. Inter draws the text, found in this order:
//!
//! 1. the file `VOXMASQ_OVERLAY_FONT` names,
//! 2. `InterVariable.ttf` beside the program, where packages install it, or in
//!    `../lib/voxmasq` from it, for a program installed in `<prefix>/bin`,
//! 3. the Inter family through fontconfig, then fontconfig's sans-serif font.
//!
//! Characters the font lacks, such as Chinese or Japanese, are drawn with the
//! font fontconfig picks for them. fontconfig is loaded through libloading only
//! when the first two places hold no font or a character is missing, so drafts
//! Inter covers never load it.

use std::collections::HashMap;
use std::ffi::{CStr, c_char, c_int, c_void};
use std::path::{Path, PathBuf};

use libloading::Library;
use swash::{FontRef, NormalizedCoord};

/// The font file packages install beside the program.
pub const FILE: &str = "InterVariable.ttf";
/// Voxmasq's private folder, relative to a program in `<prefix>/bin`.
const PRIVATE: &str = "../lib/voxmasq";

type Pointer = *mut c_void;
type FcBool = c_int;
const FC_MATCH_PATTERN: c_int = 0;
const FC_RESULT_MATCH: c_int = 0;
// FC_WEIGHT_MEDIUM, for a family installed as static weights.
const FC_WEIGHT_MEDIUM: c_int = 100;

/// The few fontconfig calls a lookup needs.
struct Fontconfig {
    config: Pointer,
    pattern_create: unsafe extern "C" fn() -> Pointer,
    pattern_destroy: unsafe extern "C" fn(Pointer),
    charset_create: unsafe extern "C" fn() -> Pointer,
    charset_add_char: unsafe extern "C" fn(Pointer, u32) -> FcBool,
    charset_destroy: unsafe extern "C" fn(Pointer),
    add_charset: unsafe extern "C" fn(Pointer, *const c_char, Pointer) -> FcBool,
    add_string: unsafe extern "C" fn(Pointer, *const c_char, *const c_char) -> FcBool,
    add_integer: unsafe extern "C" fn(Pointer, *const c_char, c_int) -> FcBool,
    config_substitute: unsafe extern "C" fn(Pointer, Pointer, c_int) -> FcBool,
    default_substitute: unsafe extern "C" fn(Pointer),
    font_match: unsafe extern "C" fn(Pointer, Pointer, *mut c_int) -> Pointer,
    get_string: unsafe extern "C" fn(Pointer, *const c_char, c_int, *mut *const c_char) -> c_int,
    get_integer: unsafe extern "C" fn(Pointer, *const c_char, c_int, *mut c_int) -> c_int,
    _library: Library,
}

/// A font file and face that fontconfig matched, with the family it reports.
struct Matched {
    file: String,
    index: u32,
    family: String,
}

impl Fontconfig {
    fn load() -> Option<Fontconfig> {
        // Nix compiles in its own fontconfig. Elsewhere the dynamic loader
        // finds the system's.
        let path = option_env!("VOXMASQ_FONTCONFIG").unwrap_or("libfontconfig.so.1");
        // SAFETY: each symbol has fontconfig's documented C signature, and the
        // library stays loaded for as long as the copied function pointers live.
        unsafe {
            let library = Library::new(path).ok()?;
            macro_rules! symbol {
                ($name:literal) => {
                    *library.get(concat!($name, "\0").as_bytes()).ok()?
                };
            }
            let init: unsafe extern "C" fn() -> Pointer = symbol!("FcInitLoadConfigAndFonts");
            let fontconfig = Fontconfig {
                config: std::ptr::null_mut(),
                pattern_create: symbol!("FcPatternCreate"),
                pattern_destroy: symbol!("FcPatternDestroy"),
                charset_create: symbol!("FcCharSetCreate"),
                charset_add_char: symbol!("FcCharSetAddChar"),
                charset_destroy: symbol!("FcCharSetDestroy"),
                add_charset: symbol!("FcPatternAddCharSet"),
                add_string: symbol!("FcPatternAddString"),
                add_integer: symbol!("FcPatternAddInteger"),
                config_substitute: symbol!("FcConfigSubstitute"),
                default_substitute: symbol!("FcDefaultSubstitute"),
                font_match: symbol!("FcFontMatch"),
                get_string: symbol!("FcPatternGetString"),
                get_integer: symbol!("FcPatternGetInteger"),
                _library: library,
            };
            let config = init();
            (!config.is_null()).then_some(Fontconfig {
                config,
                ..fontconfig
            })
        }
    }

    /// The best match for a family, and optionally a character it must have.
    fn matched(&self, family: &CStr, ch: Option<char>) -> Option<Matched> {
        // SAFETY: patterns and charsets are created and destroyed here, and the
        // strings are copied before the pattern that owns them is destroyed.
        unsafe {
            let pattern = (self.pattern_create)();
            if let Some(ch) = ch {
                let charset = (self.charset_create)();
                (self.charset_add_char)(charset, ch as u32);
                (self.add_charset)(pattern, c"charset".as_ptr(), charset);
                (self.charset_destroy)(charset);
            } else {
                (self.add_integer)(pattern, c"weight".as_ptr(), FC_WEIGHT_MEDIUM);
            }
            (self.add_string)(pattern, c"family".as_ptr(), family.as_ptr());
            (self.config_substitute)(self.config, pattern, FC_MATCH_PATTERN);
            (self.default_substitute)(pattern);
            let mut result = 0;
            let found = (self.font_match)(self.config, pattern, &mut result);
            (self.pattern_destroy)(pattern);
            if found.is_null() {
                return None;
            }
            let string = |name: &CStr| {
                let mut value: *const c_char = std::ptr::null();
                ((self.get_string)(found, name.as_ptr(), 0, &mut value) == FC_RESULT_MATCH
                    && !value.is_null())
                .then(|| CStr::from_ptr(value).to_string_lossy().into_owned())
            };
            let file = string(c"file");
            let family = string(c"family").unwrap_or_default();
            let mut index: c_int = 0;
            (self.get_integer)(found, c"index".as_ptr(), 0, &mut index);
            (self.pattern_destroy)(found);
            // The upper 16 bits name an instance of a variable font, which the
            // overlay sets through its own weight instead.
            Some(Matched {
                file: file?,
                index: index.max(0) as u32 & 0xffff,
                family,
            })
        }
    }
}

/// A font that draws some characters, with its variation coordinates.
pub struct Face {
    pub font: FontRef<'static>,
    pub coords: Vec<NormalizedCoord>,
}

impl Face {
    pub fn new(font: FontRef<'static>, weight: f32) -> Face {
        let coords = font
            .variations()
            .normalized_coords([("wght", weight)])
            .collect();
        Face { font, coords }
    }

    pub fn has(&self, ch: char) -> bool {
        self.font.charmap().map(ch) != 0
    }
}

/// The overlay's font, and the fallback for the characters it lacks.
pub fn primary(weight: f32) -> Result<(Face, Fallback), String> {
    if let Some(path) = std::env::var_os("VOXMASQ_OVERLAY_FONT") {
        let path = PathBuf::from(path);
        let face = load(&path, 0, weight)
            .ok_or_else(|| format!("{}: not a readable font", path.display()))?;
        return Ok((face, Fallback::default()));
    }
    // current_exe resolves symbolic links, so a link to the program, as Nix
    // installs one in bin, still finds the font in the program's own folder.
    // A program installed in <prefix>/bin finds it in <prefix>/lib/voxmasq.
    let folder = std::env::current_exe()
        .ok()
        .and_then(|exe| Some(exe.parent()?.to_path_buf()));
    let places = folder
        .iter()
        .flat_map(|folder| [folder.join(FILE), folder.join(PRIVATE).join(FILE)]);
    if let Some(face) = places.into_iter().find_map(|path| load(&path, 0, weight)) {
        return Ok((face, Fallback::default()));
    }
    let fontconfig = Fontconfig::load().ok_or(format!(
        "no font: {FILE} is not beside the overlay or in {PRIVATE}, and fontconfig cannot be loaded"
    ))?;
    // Inter 4 names its variable font "Inter Variable" and its static fonts
    // "Inter". fontconfig answers every request, so a match counts only when
    // it is the family asked for. The default sans-serif font comes last.
    let face = [c"Inter Variable", c"Inter"]
        .into_iter()
        .filter_map(|family| {
            let found = fontconfig.matched(family, None)?;
            found
                .family
                .eq_ignore_ascii_case(family.to_str().ok()?)
                .then_some(found)
        })
        .chain(fontconfig.matched(c"sans-serif", None))
        .find_map(|found| load(Path::new(&found.file), found.index, weight))
        .ok_or("no font: fontconfig finds neither Inter nor a sans-serif font")?;
    Ok((face, Fallback::with(fontconfig)))
}

/// Faces found so far, by character and by file.
#[derive(Default)]
pub struct Fallback {
    fontconfig: Option<Option<Fontconfig>>,
    chars: HashMap<char, Option<usize>>,
    files: HashMap<(String, u32), usize>,
}

impl Fallback {
    /// A fallback that reuses the fontconfig the primary font was found with.
    fn with(fontconfig: Fontconfig) -> Fallback {
        Fallback {
            fontconfig: Some(Some(fontconfig)),
            ..Fallback::default()
        }
    }

    /// The index in `faces` of a face that draws `ch`, loading it if needed.
    pub fn face(&mut self, ch: char, faces: &mut Vec<Face>, weight: f32) -> Option<usize> {
        if let Some(found) = self.chars.get(&ch) {
            return *found;
        }
        let fontconfig = self
            .fontconfig
            .get_or_insert_with(Fontconfig::load)
            .as_ref();
        let found = fontconfig
            .and_then(|fc| fc.matched(c"sans-serif", Some(ch)))
            .and_then(|found| {
                let key = (found.file, found.index);
                let index = match self.files.get(&key) {
                    Some(&index) => index,
                    None => {
                        let face = load(Path::new(&key.0), key.1, weight)?;
                        faces.push(face);
                        self.files.insert(key, faces.len() - 1);
                        faces.len() - 1
                    }
                };
                faces[index].has(ch).then_some(index)
            });
        self.chars.insert(ch, found);
        found
    }
}

/// Maps a font rather than reading it, so its pages stay shared and evictable.
fn load(path: &Path, index: u32, weight: f32) -> Option<Face> {
    let file = std::fs::File::open(path).ok()?;
    // SAFETY: font files are read-only in a package's folder or the system's
    // font folders, and nobody truncates them while the overlay runs.
    let map = unsafe { memmap2::Mmap::map(&file) }.ok()?;
    let data: &'static [u8] = Box::leak(Box::new(map));
    Some(Face::new(
        FontRef::from_index(data, index as usize)?,
        weight,
    ))
}
