import { useInfiniteQuery } from "@tanstack/react-query";
import { CircleCheck, Clock, TriangleAlert, Undo2 } from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";
import { FilterLinks } from "@/components/ui/filter-links";
import { formatMoment, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AdminPaymentRow, type PaymentShow, paymentsQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { RowCard } from "../components/RowCard";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";

const SHOW: Record<PaymentShow, string> = {
  paid: "Paid",
  attention: "Needs attention",
  on_its_way: "Refund on its way",
  refunded: "Refunded",
};
const SHOWS = Object.keys(SHOW) as PaymentShow[];

export function PaymentsPage() {
  useDocumentTitle("Payments");
  const { pathWith, oneOf } = useFilters();
  const show = oneOf("show", SHOWS);
  return (
    <DashboardShell
      title="Payments"
      description="Bookings that are paid online, newest first. Open one to refund it."
    >
      <FilterLinks
        label="Filter payments"
        links={[null, ...SHOWS].map((one) => ({
          to: pathWith({ show: one }),
          text: one ? SHOW[one] : "All",
          current: one === show,
        }))}
      />
      <AdminList
        query={useInfiniteQuery(paymentsQuery(show))}
        what={["payment", "payments"]}
        narrowed={show !== null}
        all={listPath("payments")}
        none="Payments show up here once a traveler opens the payment page."
      >
        {(payment) => <PaymentRow payment={payment} />}
      </AdminList>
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
    <RowCard
      to={onePath("bookings", payment.reference_id)}
      title={payment.name}
      badge={<Badge look={badge}>{text}</Badge>}
    >
      <p>
        {formatPrice(payment.amount, currency)}
        {payment.mode === "test" ? ", test, no real money" : ""}
      </p>
      <p className="text-muted-foreground">
        {paidAt ? `Paid ${formatMoment(paidAt)}` : `Started ${formatMoment(payment.created_at)}`}
      </p>
      {back.length ? <p>{back.join(", ")}</p> : null}
    </RowCard>
  );
}
