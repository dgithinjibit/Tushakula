use tracing_subscriber::{layer::SubscriberExt, util::SubscriberInitExt};

#[tokio::main]
async fn main() {
    tracing_subscriber::registry()
        .with(tracing_subscriber::EnvFilter::new(
            std::env::var("RUST_LOG").unwrap_or_else(|_| "info".into()),
        ))
        .with(tracing_subscriber::fmt::layer())
        .init();

    let config = rust_core::config::AppConfig::from_env();
    tracing::info!("Starting Tushakula voice agent on {}", config.bind_addr);

    if let Err(e) = rust_core::run(config).await {
        tracing::error!("Server failed: {e}");
    }
}