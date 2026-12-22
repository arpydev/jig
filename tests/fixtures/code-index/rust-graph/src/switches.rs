use crate::pricing::large;

struct Row {
    #[cfg(unix)]
    pub item: std::collections::HashMap<u8, crate::pricing::Item>,
    size: crate::pricing::Size,
}

#[cfg(any(unix, target_os = "windows"))]
#[inline]
#[cfg(not(feature = "off"))]
fn both<A, B>(_: A, _: B) -> u32 {
    #[cfg(debug_assertions)]
    let _ = if true {
        large()
    } else {
        large()
    };
    large()
}

fn plain() -> u32 {
    large()
}

mod inner {
    #![cfg(unix)]
    use crate::pricing::VAT;
}

fn last(_: Row) -> u32 {
    large()
}

struct Pair { #[cfg(unix)] a: crate::pricing::Size, b: crate::pricing::Size }
