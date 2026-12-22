use shop::orders::place_order as place;
use shop::shipping as posting;

mod util {
    pub fn go() {}
}

mod orders {
    pub fn place_order() {}
}

fn main() {
    util::go();
    crate::orders::place_order();
    place(&[]);
    posting::made();
}

use shop::orders::*;

fn total(_: Totals) { shop::orders::place_order(&[]); }

mod switches;
