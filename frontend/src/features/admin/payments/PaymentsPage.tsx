import { useInfiniteQuery } from "@tanstack/react-query";
import { CircleCheck, Clock, TriangleAlert, Undo2 } from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";
import { FilterTabs } from "@/components/ui/filter-tabs";
import { Cell, type Columns, ListPanel, ListRow } from "@/components/ui/list-panel";
import { formatMoment, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AdminPaymentRow, type PaymentShow, paymentsQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";

const SHOW: Record<PaymentShow, string> = {
  paid: "Paid",
  attention: "Needs attention",
  on_its_way: "Refund on its way",
  refunded: "Refunded",
};
const SHOWS = Object.keys(SHOW) as PaymentShow[];

const PAYMENT_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[minmax(0,1.8fr)_minmax(0,1.4fr)_minmax(0,1.5fr)_minmax(0,1.1fr)_1rem]",
  heads: ["Traveler and tour", "Amount", "When", "State"],
};

export function PaymentsPage() {
  useDocumentTitle("Payments");
  const { pathWith, oneOf } = useFilters();
  const show = oneOf("show", SHOWS);
  return (
    <DashboardShell
      title="Payments"
      description="Bookings that are paid online, newest first. Open one to refund it."
    >
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter payments"
          links={[null, ...SHOWS].map((one) => ({
            to: pathWith({ show: one }),
            text: one ? SHOW[one] : "All",
            current: one === show,
          }))}
        />
        <AdminList
          columns={PAYMENT_COLUMNS}
          query={useInfiniteQuery(paymentsQuery(show))}
          what={["payment", "payments"]}
          narrowed={show !== null}
          all={listPath("payments")}
          none="Payments show up here once a traveler opens the payment page."
        >
          {(payment) => <PaymentRow payment={payment} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

function look(payment: AdminPaymentRow): [BadgeLook, string] {
  if (payment.needs_attention) return [{ Icon: TriangleAlert, tone: "danger" }, "Needs attention"];
  if (Number(payment.refunding) > 0) return [{ Icon: Clock, tone: "info" }, "Refund on its way"];
  if (Number(payment.refunded) > 0) return [{ Icon: Undo2, tone: "done" }, "Refunded"];
  if (payment.state === "paid") return [{ Icon: CircleCheck, tone: "success" }, "Paid"];
  return [{ Icon: Clock, tone: "neutral" }, "Not paid yet"];
}

function PaymentRow({ payment }: { payment: AdminPaymentRow }) {
  const { currency, paid_at: paidAt, refunded, refunding } = payment;
  const [badge, text] = look(payment);
  const back = [
    Number(refunded) > 0 ? `${formatPrice(refunded, currency)} went back` : null,
    Number(refunding) > 0 ? `${formatPrice(refunding, currency)} still has to go back` : null,
  ].filter(Boolean);
  return (
    <ListRow
      columns={PAYMENT_COLUMNS}
      to={onePath("bookings", payment.reference_id)}
      title={payment.name}
      end={<Badge look={badge}>{text}</Badge>}
    >
      <Cell>
        <span className="font-semibold">{formatPrice(payment.amount, currency)}</span>
        {payment.mode === "test" ? ", test, no real money" : ""}
      </Cell>
      <Cell tone="muted">
        {paidAt ? `Paid ${formatMoment(paidAt)}` : `Started ${formatMoment(payment.created_at)}`}
      </Cell>
      {back.length ? <Cell wide>{back.join(", ")}</Cell> : null}
    </ListRow>
  );
}
