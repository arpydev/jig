#[cfg(windows)]
use crate::pricing::VAT;
use crate::missing::Carrier;
use crate::orders as sales;
use crate::pricing::*;

pub mod label {
    pub(super) mod paper {
        pub(crate) fn sheet() -> usize {
            super::super::sales::place_order(&[]).len()
        }
    }

    pub(in crate::shipping) fn print(name: super::Carrier) -> missing::Paper {
        paper::sheet();
        unknown(name)
    }

    #[derive(Clone)]
    pub struct Label;
}

#[cfg(windows)]
mod legacy;

macro_rules! make {
    ($name:ident) => {
        pub fn $name() -> u32 {
            $crate::pricing::price_of(helper(1))
        }
    };
}
make!(made);

fn ship() -> u32 {
    let _ = label::Label.clone();
    made() + large()
}

macro_rules! hide {
    () => {
        mod hidden {
            pub fn go() {}
        }
    };
}
hide!();

fn find() {
    hidden::go();
}
