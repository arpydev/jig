use std::collections::{
    BTreeMap,
    HashMap as Map,
};

use crate::pricing::{self, large, Priced};
use crate::{price_of as cost, Product};
use tag::tag;

pub type Totals = BTreeMap<String, u32>;

pub fn place_order(names: &[&str]) -> Totals {
    let mut seen: Map<String, u32> = Map::new();
    let mut totals = Totals::new();
    for name in names {
        let item = Product::new(name);
        let label = "é cost(&item)"; totals.insert(label.to_string(), cost(&item));
        seen.insert(tag(&item.name), item.price());
    }
    totals.insert("large".to_string(), large() + pricing::price_of(&Product::new("x")));
    totals
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_large_line_is_added() {
        assert_eq!(place_order(&["pen"]).len(), 2);
    }
}
