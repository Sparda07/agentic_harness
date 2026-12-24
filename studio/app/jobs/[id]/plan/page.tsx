import { Suspense } from "react";
import PlanForm from "@/components/PlanForm";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <PlanForm />
    </Suspense>
  );
}
