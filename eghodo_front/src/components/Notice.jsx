/** One line that says what went wrong, read aloud by screen readers. */
export function Problem({ children, onRetry }) {
  if (!children) return null;
  return (
    <p className="problem" role="alert">
      {children}{" "}
      {onRetry && (
        <button type="button" className="link" onClick={onRetry}>
          Try again
        </button>
      )}
    </p>
  );
}

/** Slow work that is still going. `part` runs from 0 to 1 when it is known. */
export function Working({ children, part }) {
  return (
    <div className="working" role="status">
      <span className="bar" aria-hidden="true">
        <span className={part === undefined ? "moving" : ""} style={part === undefined ? undefined : { width: `${part * 100}%` }} />
      </span>
      <span>{children}</span>
    </div>
  );
}
