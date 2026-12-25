import { useCallback, useState } from "react";

import { api } from "../utils/api_action";
import { asMoney } from "../utils/format_action";
import { useRepeat, useTask } from "../utils/use_load";
import { Problem } from "./Notice";

/** Opens the Bachs page in a new tab, and waits here until the payment has arrived. */
export default function Pay_Button({ kind, target, price, onPaid }) {
  const [order, setOrder] = useState(null);
  const { busy, error, run } = useTask();

  async function pay() {
    // The tab opens at the click itself, because browsers block one that opens later.
    const tab = window.open("", "_blank");
    const answer = await run(() => api("/orders", { method: "POST", body: { kind, target } }));
    if (!answer) {
      tab?.close();
      return;
    }
    if (tab) {
      tab.opener = null;
      tab.location.href = answer.data.url;
    }
    setOrder(answer.data);
  }

  const look = useCallback(async () => {
    const { data } = await api(`/orders/${order.id}`).catch(() => ({ data: order }));
    if (data.status === "open") return;
    setOrder(null);
    if (data.status === "paid") onPaid();
  }, [order, onPaid]);
  useRepeat(look, Boolean(order), 4000);

  return (
    <div className="pay">
      <button type="button" className="main" disabled={busy} onClick={pay}>
        Pay {asMoney(price)}
      </button>
      {order && (
        <p role="status">
          Waiting for your payment.{" "}
          <a href={order.url} target="_blank" rel="noreferrer">
            Open the payment page
          </a>
        </p>
      )}
      <Problem>{error}</Problem>
    </div>
  );
}
