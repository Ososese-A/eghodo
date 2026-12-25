import { useId } from "react";

/** A label, its input, and what is wrong with it. `as` may be a textarea or a select. */
export default function Field({ label, help, error, as: Input = "input", children, ...rest }) {
  const id = useId();
  const note = error || help;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <Input id={id} aria-invalid={Boolean(error)} aria-describedby={note ? `${id}n` : undefined} {...rest}>
        {children}
      </Input>
      {note && (
        <p id={`${id}n`} className={error ? "problem" : "help"}>
          {note}
        </p>
      )}
    </div>
  );
}
