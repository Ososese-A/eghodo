import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import Login from "../src/screens/Login";
import { api, getToken, saveToken } from "../src/utils/api_action";

const answer = (status, body) => ({ ok: status < 300, status, json: async () => body });

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal("fetch", vi.fn());
});
afterEach(cleanup);

async function logIn() {
  await userEvent.type(screen.getByLabelText("Email"), "dev@example.com");
  await userEvent.type(screen.getByLabelText("Password"), "long password 1");
  await userEvent.click(screen.getByRole("button", { name: "Log in" }));
}

it("logs in and keeps the token", async () => {
  fetch.mockResolvedValue(answer(200, { data: { token: "abc" } }));
  const onDone = vi.fn();
  render(<Login onDone={onDone} />);
  await logIn();
  expect(onDone).toHaveBeenCalledOnce();
  expect(getToken()).toBe("abc");
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ email: "dev@example.com", password: "long password 1" });
});

it("says why a login did not work", async () => {
  const error = { code: "WRONG_LOGIN", message: "The email or password is wrong.", fields: {} };
  fetch.mockResolvedValue(answer(401, { error }));
  const onDone = vi.fn();
  render(<Login onDone={onDone} />);
  await logIn();
  expect(await screen.findByText("The email or password is wrong.")).toBeTruthy();
  expect(onDone).not.toHaveBeenCalled();
});

it("logs out when the login ran out", async () => {
  saveToken("old");
  fetch.mockResolvedValue(answer(401, { msg: "Token has expired" }));
  await expect(api("/projects")).rejects.toThrow("Log in again.");
  expect(getToken()).toBe(null);
});

it("does not send the login to public pages", async () => {
  saveToken("abc");
  fetch.mockResolvedValue(answer(200, { data: {} }));
  await api("/public/houses/x");
  expect(fetch.mock.calls[0][1].headers.Authorization).toBeUndefined();
});
