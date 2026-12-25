import { Problem } from "../components/Notice";
import { asDay, asMoney } from "../utils/format_action";
import { useLoad } from "../utils/use_load";

const STATUS = { paid: "Paid", open: "Waiting for payment", expired: "Link ran out", cancelled: "Cancelled", new: "Not started" };

export default function Payments() {
  const { data: orders, error, load } = useLoad("/orders");
  if (!orders) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;
  return (
    <>
      <h1>Payments</h1>
      {!orders.length && <p className="lead">You pay once for each walkthrough that you share, and for each scan after the first.</p>}
      {orders.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>For</th>
                <th>Date</th>
                <th className="number">Amount</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((order) => (
                <tr key={order.id}>
                  <td>{order.title}</td>
                  <td>{asDay(order.created_at)}</td>
                  <td className="number">{asMoney(order.amount)}</td>
                  <td>
                    {STATUS[order.status]}{" "}
                    {order.url && (
                      <a href={order.url} target="_blank" rel="noreferrer">
                        Pay now
                      </a>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
