//! Split brain replies into TTS-friendly tokens.
//!
//! Twilio speaks each `text` token as it arrives, so smaller chunks mean
//! lower perceived latency. We split on word boundaries and cap chunk length.

const MAX_CHUNK_CHARS: usize = 120;

/// Split `text` into speakable chunks. Empty input yields no chunks.
pub fn chunk_text(text: &str) -> Vec<String> {
    let trimmed = text.trim();
    if trimmed.is_empty() {
        return Vec::new();
    }
    let mut chunks = Vec::new();
    let mut current = String::new();

    for word in trimmed.split_whitespace() {
        if !current.is_empty()
            && current.len() + word.len() + 1 > MAX_CHUNK_CHARS
        {
            chunks.push(current.trim_end().to_string());
            current = String::new();
        }
        if !current.is_empty() {
            current.push(' ');
        }
        current.push_str(word);
    }
    if !current.trim().is_empty() {
        chunks.push(current.trim_end().to_string());
    }
    chunks
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_and_whitespace_yield_no_chunks() {
        assert!(chunk_text("").is_empty());
        assert!(chunk_text("   \n\t ").is_empty());
    }

    #[test]
    fn short_text_is_a_single_chunk() {
        let chunks = chunk_text("Your refund is on the way.");
        assert_eq!(chunks, vec!["Your refund is on the way."]);
    }

    #[test]
    fn long_text_splits_on_word_boundaries_under_cap() {
        let text = "word ".repeat(100); // 500 chars
        let chunks = chunk_text(&text);
        assert!(chunks.len() > 1, "should split");
        for c in &chunks {
            assert!(c.len() <= MAX_CHUNK_CHARS, "chunk too long: {c}");
            assert!(!c.starts_with(' '), "no leading spaces");
            assert!(!c.ends_with(' '), "no trailing spaces");
        }
        // Reassembly preserves all words.
        let rejoined = chunks.join(" ");
        assert_eq!(rejoined.split_whitespace().count(), 100);
    }

    #[test]
    fn single_giant_word_is_emitted_whole() {
        // A word longer than the cap must still be spoken, not dropped.
        let giant = "a".repeat(300);
        let chunks = chunk_text(&giant);
        assert_eq!(chunks.len(), 1);
        assert_eq!(chunks[0].len(), 300);
    }

    #[test]
    fn unicode_text_survives_chunking() {
        // Swahili + emoji must not panic or corrupt.
        let text = "Nataka refund ya oda yangu 🙏 haraka tafadhali";
        let chunks = chunk_text(text);
        assert_eq!(chunks.join(" "), text);
    }

    #[test]
    fn last_chunk_marker_alignment() {
        let chunks = chunk_text("One two three four. Five six seven eight.");
        let n = chunks.len();
        for (i, c) in chunks.iter().enumerate() {
            let is_last = i == n - 1;
            let frame = crate::ws::frames::TextFrame::chunk(c.clone(), is_last);
            assert_eq!(frame.last, is_last);
        }
    }
}