use std::collections::BTreeMap;

type Parsed<'a> = (BTreeMap<&'static str, &'a str>, Vec<&'a str>);

pub fn parse<'a>(args: &'a [String], names: &[&'static str]) -> Option<Parsed<'a>> {
    let mut options = BTreeMap::new();
    let mut rest = Vec::new();
    let mut args = args.iter().map(String::as_str);
    while let Some(arg) = args.next() {
        if arg == "--" {
            rest.extend(args.by_ref());
        } else if let Some(name) = arg.strip_prefix("--") {
            let known = names.iter().find(|known| **known == name)?;
            if options.insert(*known, args.next()?).is_some() {
                return None;
            }
        } else {
            rest.push(arg);
        }
    }
    Some((options, rest))
}
