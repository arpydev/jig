use std::fmt;

pub const VAT: u32 = 20;

pub struct Item {
    pub name: String,
}

pub(crate) enum Size {
    Small,
    Large(u32),
}

pub trait Priced {
    fn price(&self) -> u32;
}

impl Priced for Item {
    fn price(&self) -> u32 {
        price_of(self)
    }
}

impl Item {
    pub fn new(name: &str) -> Self {
        Self { name: String::from(name) }
    }
}

impl fmt::Display for Item {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}", self.name)
    }
}

pub fn price_of(item: &Item) -> u32 {
    let len = u32::try_from(item.name.len()).unwrap_or(0);
    len * VAT
}

fn size_of(size: &Size) -> u32 {
    match size {
        Size::Small => 1,
        Size::Large(n) => *n,
    }
}

pub(crate) fn large() -> u32 {
    size_of(&Size::Large(3)) + size_of(&Size::Small)
}
