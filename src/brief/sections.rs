pub struct Section {
    pub name: String,
    pub heading: String,
    pub body: String,
}

impl Section {
    fn is(&self, wanted: &str) -> bool {
        self.name
            .strip_prefix(wanted)
            .is_some_and(|rest| rest.is_empty() || rest.starts_with(" ("))
    }

    fn whole(&self) -> String {
        format!("{}\n\n{}", self.heading, self.body)
    }
}

pub struct Document {
    pub intro: String,
    pub sections: Vec<Section>,
}

fn heading(line: &str) -> Option<&str> {
    let name = line
        .strip_prefix("## ")
        .or_else(|| line.strip_prefix("# "))?;
    Some(name.trim())
}

fn text(lines: &[&str]) -> String {
    lines.join("\n").trim_matches('\n').trim_end().to_string()
}

impl Document {
    pub fn parse(source: &str) -> Document {
        let mut lines: Vec<&str> = source.lines().collect();
        if lines.first().is_some_and(|line| line.starts_with("# ")) {
            lines.remove(0);
        }
        let mut fenced = false;
        let mut starts = Vec::new();
        for (at, line) in lines.iter().enumerate() {
            if line.trim_start().starts_with("```") {
                fenced = !fenced;
            } else if let Some(name) = heading(line).filter(|_| !fenced) {
                starts.push((at, name));
            }
        }
        let ends = starts.iter().skip(1).map(|(at, _)| *at);
        let sections = starts
            .iter()
            .zip(ends.chain([lines.len()]))
            .map(|((at, name), end)| Section {
                name: (*name).to_string(),
                heading: lines[*at].trim_end().to_string(),
                body: text(&lines[at + 1..end]),
            })
            .collect();
        let intro = starts.first().map_or(lines.len(), |(at, _)| *at);
        Document {
            intro: text(&lines[..intro]),
            sections,
        }
    }

    pub fn take(&mut self, wanted: &str) -> Option<Section> {
        let at = self.sections.iter().position(|s| s.is(wanted))?;
        Some(self.sections.remove(at)).filter(|s| !s.body.is_empty())
    }

    pub fn rest(&self) -> String {
        let sections = self.sections.iter().map(Section::whole);
        let intro = Some(self.intro.clone()).filter(|intro| !intro.is_empty());
        intro
            .into_iter()
            .chain(sections)
            .collect::<Vec<_>>()
            .join("\n\n")
    }
}
