use axum::{
    Json,
    http::StatusCode,
    response::{IntoResponse, Response},
};

#[derive(Debug)]
pub enum Error {
    Bad(&'static str),
    Unauthorized,
    Forbidden,
    NotFound,
    Conflict(&'static str),
    TooMany,
    TooLarge,
    Unavailable(&'static str),
    Internal(String),
}
pub type Result<T> = std::result::Result<T, Error>;

impl std::fmt::Display for Error {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{self:?}")
    }
}
impl std::error::Error for Error {}

impl From<libsql::Error> for Error {
    fn from(e: libsql::Error) -> Self {
        Error::Internal(e.to_string())
    }
}
impl From<autodex_core::Error> for Error {
    fn from(e: autodex_core::Error) -> Self {
        match e {
            autodex_core::Error::Bad(m) => Error::Bad(m),
            autodex_core::Error::TooLarge => Error::TooLarge,
            autodex_core::Error::Internal(m) => Error::Internal(m),
        }
    }
}
impl IntoResponse for Error {
    fn into_response(self) -> Response {
        let (s, m) = match self {
            Error::Bad(m) => (StatusCode::BAD_REQUEST, m),
            Error::Unauthorized => (StatusCode::UNAUTHORIZED, "authentication required"),
            Error::Forbidden => (StatusCode::FORBIDDEN, "forbidden"),
            Error::NotFound => (StatusCode::NOT_FOUND, "not found"),
            Error::Conflict(m) => (StatusCode::CONFLICT, m),
            Error::TooMany => (StatusCode::TOO_MANY_REQUESTS, "rate limit exceeded"),
            Error::TooLarge => (StatusCode::PAYLOAD_TOO_LARGE, "image too large"),
            Error::Unavailable(m) => (StatusCode::SERVICE_UNAVAILABLE, m),
            // Details go to the log (journald), never to the client.
            Error::Internal(e) => {
                eprintln!("internal error: {e}");
                (StatusCode::INTERNAL_SERVER_ERROR, "internal error")
            }
        };
        (s, Json(serde_json::json!({ "error": m }))).into_response()
    }
}
