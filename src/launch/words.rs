use super::record::Records;
use super::{Launch, Launcher};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};

const VERSION: u64 = 1;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Delivery {
    Sent,
    PassedIn,
    Read,
    Answered,
    Missed,
}

const DELIVERIES: [(Delivery, &str); 5] = [
    (Delivery::Sent, "sent"),
    (Delivery::PassedIn, "passed in"),
    (Delivery::Read, "read"),
    (Delivery::Answered, "answered"),
    (Delivery::Missed, "missed"),
];

#[derive(Debug, Clone, PartialEq)]
pub struct Message {
    pub id: String,
    pub launch: String,
    pub turn: u64,
    pub words: String,
    pub delivery: Delivery,
}

impl Message {
    fn json(&self) -> Value {
        let state = DELIVERIES.iter().find(|(known, _)| *known == self.delivery);
        json!({
            "version": VERSION,
            "id": self.id,
            "launch": self.launch,
            "turn": self.turn,
            "words": self.words,
            "state": state.map(|(_, name)| name),
        })
    }

    fn parse(value: &Value) -> Option<Message> {
        let text = |key: &str| value[key].as_str().map(ToString::to_string);
        let delivery = DELIVERIES.iter().find(|(_, name)| value["state"] == *name);
        Some(Message {
            id: text("id")?,
            launch: text("launch")?,
            turn: value["turn"].as_u64()?,
            words: text("words")?,
            delivery: delivery?.0,
        })
    }
}

impl Message {
    pub fn answer(&self) -> String {
        format!("My answer:\n{}", self.words)
    }

    fn moved_to(&mut self, delivery: Delivery, records: &Records) -> Result<(), String> {
        self.delivery = delivery;
        records.keep(self)
    }
}

impl Records {
    fn words(&self) -> PathBuf {
        self.folder.join("words")
    }

    fn message(&self, id: &str) -> Result<Message, String> {
        let known = !id.is_empty() && id.chars().all(|c| c.is_ascii_hexdigit() || c == '-');
        let path = self.words().join(format!("{id}.json"));
        let text = known.then(|| fs::read_to_string(&path).ok()).flatten();
        let value = text.and_then(|text| serde_json::from_str(&text).ok());
        let message = value.and_then(|value| Message::parse(&value));
        message.ok_or_else(|| format!("no message '{id}' in {}", self.words().display()))
    }

    fn keep(&self, message: &Message) -> Result<(), String> {
        let path = self.words().join(format!("{}.json", message.id));
        let fresh = path.with_extension("new");
        fs::create_dir_all(self.words())
            .and_then(|()| fs::write(&fresh, format!("{:#}\n", message.json())))
            .and_then(|()| fs::rename(&fresh, &path))
            .map_err(|e| format!("can't save {}: {e}", path.display()))
    }

    fn messages(&self, launch: &str) -> Vec<Message> {
        let entries = fs::read_dir(self.words()).into_iter().flatten().flatten();
        let ids = entries.filter_map(|entry| {
            let path = entry.path();
            let json = path.extension().is_some_and(|e| e == "json");
            let id = path.file_stem()?.to_str()?.to_string();
            json.then_some(id)
        });
        let messages = ids.filter_map(|id| self.message(&id).ok());
        messages
            .filter(|message| message.launch == launch)
            .collect()
    }
}

pub fn given(run_data: &Path, id: &str) -> Option<Message> {
    let message = Records::new(run_data).message(id).ok()?;
    matches!(message.delivery, Delivery::PassedIn | Delivery::Read).then_some(message)
}

impl Launcher {
    pub fn message(&self, id: &str) -> Result<Message, String> {
        self.records.message(id)
    }

    pub fn pass_in(&self, id: &str) -> Result<(), String> {
        let mut message = self.records.message(id)?;
        if message.delivery != Delivery::Sent {
            return Err(format!("message {id} was already passed on"));
        }
        message.moved_to(Delivery::PassedIn, &self.records)
    }

    pub fn refuse(&self, id: &str) -> Result<(), String> {
        let mut message = self.records.message(id)?;
        if message.delivery == Delivery::Sent {
            message.moved_to(Delivery::Missed, &self.records)?;
        }
        Ok(())
    }

    pub(super) fn read(&self, id: &str) -> Result<(), String> {
        let mut message = self.records.message(id)?;
        message.moved_to(Delivery::Read, &self.records)
    }

    pub(super) fn miss(&self, id: &str) -> Result<(), String> {
        let mut message = self.records.message(id)?;
        message.moved_to(Delivery::Missed, &self.records)
    }

    pub(super) fn sent_to(&self, launch: &Launch) -> Vec<Message> {
        let mut messages = self.records.messages(&launch.id);
        messages.retain(|m| m.delivery == Delivery::Sent && launch.turn == Some(m.turn));
        messages
    }

    pub(super) fn leave_behind(&self, launch: &str, but: Option<&str>) -> Result<(), String> {
        let open = [Delivery::Sent, Delivery::PassedIn, Delivery::Read];
        for mut message in self.records.messages(launch) {
            if open.contains(&message.delivery) && but != Some(message.id.as_str()) {
                message.moved_to(Delivery::Missed, &self.records)?;
            }
        }
        Ok(())
    }

    pub(super) fn settle(&self, launch: &str, succeeded: bool) -> Result<(), String> {
        for mut message in self.records.messages(launch) {
            let was = message.delivery;
            message.delivery = match was {
                Delivery::PassedIn | Delivery::Read if succeeded => Delivery::Answered,
                Delivery::Sent | Delivery::PassedIn | Delivery::Read => Delivery::Missed,
                done => done,
            };
            if message.delivery != was {
                self.records.keep(&message)?;
            }
        }
        Ok(())
    }
}
