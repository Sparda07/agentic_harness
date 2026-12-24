import { Suspense } from "react";
import ManageView from "@/components/ManageView";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <ManageView />
    </Suspense>
  );
}
