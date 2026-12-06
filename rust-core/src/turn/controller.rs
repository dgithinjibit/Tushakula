//! Turn lifecycle: at most one active turn per call, cancellable on interrupt.

use std::sync::{Arc, Mutex};
use tokio_util::sync::CancellationToken;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TurnState {
    /// No turn in flight.
    Idle,
    /// Brain call / speech in progress.
    Active,
}

#[derive(Clone)]
pub struct TurnController {
    inner: Arc<Mutex<Inner>>,
}

struct Inner {
    state: TurnState,
    token: Option<CancellationToken>,
    started: usize,
    cancelled: usize,
}

impl TurnController {
    pub fn new() -> Self {
        Self {
            inner: Arc::new(Mutex::new(Inner {
                state: TurnState::Idle,
                token: None,
                started: 0,
                cancelled: 0,
            })),
        }
    }

    /// Begin a turn. Cancels any previous active turn first (defensive).
    pub fn start_turn(&self) -> CancellationToken {
        let mut g = self.inner.lock().unwrap();
        if let Some(old) = g.token.take() {
            old.cancel();
        }
        let token = CancellationToken::new();
        g.token = Some(token.clone());
        g.state = TurnState::Active;
        g.started += 1;
        token
    }

    /// Cancel the active turn (called on `interrupt`). Idempotent.
    pub fn cancel_active(&self) {
        let mut g = self.inner.lock().unwrap();
        if let Some(t) = g.token.take() {
            t.cancel();
            g.cancelled += 1;
        }
        g.state = TurnState::Idle;
    }

    /// Mark a turn finished without cancelling (normal completion).
    pub fn finish_turn(&self) {
        let mut g = self.inner.lock().unwrap();
        g.token = None;
        g.state = TurnState::Idle;
    }

    pub fn state(&self) -> TurnState {
        self.inner.lock().unwrap().state
    }

    pub fn counters(&self) -> (usize, usize) {
        let g = self.inner.lock().unwrap();
        (g.started, g.cancelled)
    }
}

impl Default for TurnController {
    fn default() -> Self {
        Self::new()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn starts_idle() {
        let c = TurnController::new();
        assert_eq!(c.state(), TurnState::Idle);
    }

    #[test]
    fn start_turn_activates_and_returns_live_token() {
        let c = TurnController::new();
        let t = c.start_turn();
        assert_eq!(c.state(), TurnState::Active);
        assert!(!t.is_cancelled());
    }

    #[test]
    fn cancel_active_cancels_token_and_returns_idle() {
        let c = TurnController::new();
        let t = c.start_turn();
        c.cancel_active();
        assert!(t.is_cancelled(), "interrupt must cancel the token");
        assert_eq!(c.state(), TurnState::Idle);
    }

    #[test]
    fn cancel_is_idempotent_when_idle() {
        let c = TurnController::new();
        c.cancel_active();
        c.cancel_active();
        assert_eq!(c.counters(), (0, 0));
        assert_eq!(c.state(), TurnState::Idle);
    }

    #[test]
    fn starting_a_new_turn_cancels_the_previous_one() {
        let c = TurnController::new();
        let first = c.start_turn();
        let second = c.start_turn();
        assert!(first.is_cancelled(), "barge-in replaces the old turn");
        assert!(!second.is_cancelled());
        assert_eq!(c.state(), TurnState::Active);
    }

    #[test]
    fn counters_track_lifecycle() {
        let c = TurnController::new();
        c.start_turn();
        c.cancel_active();
        c.start_turn();
        c.finish_turn();
        assert_eq!(c.counters(), (2, 1));
        assert_eq!(c.state(), TurnState::Idle);
    }
}