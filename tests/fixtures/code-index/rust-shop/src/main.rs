use shop::orders::place_order;

fn main() {
    println!("{}", place_order(&["pen"]).len());
}
