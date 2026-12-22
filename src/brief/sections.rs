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

fn heading(line: &str, deepest: usize) -> Option<&str> {
    let name = line.trim_start_matches('#');
    let known = (1..=deepest).contains(&(line.len() - name.len()));
    name.strip_prefix(' ').filter(|_| known).map(str::trim)
}

fn headings<'a>(lines: &[&'a str], deepest: usize) -> Vec<(usize, &'a str)> {
    let mut fenced = false;
    let mut found = Vec::new();
    for (at, line) in lines.iter().enumerate() {
        if line.trim_start().starts_with("```") {
            fenced = !fenced;
        } else if let Some(name) = heading(line, deepest).filter(|_| !fenced) {
            found.push((at, name));
        }
    }
    found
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
        let starts = headings(&lines, 2);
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

    pub fn names(&self) -> Vec<&str> {
        let mut names = Vec::new();
        for section in &self.sections {
            let lines: Vec<&str> = section.body.lines().collect();
            names.push(section.name.as_str());
            names.extend(headings(&lines, 6).into_iter().map(|(_, name)| name));
        }
        names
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
