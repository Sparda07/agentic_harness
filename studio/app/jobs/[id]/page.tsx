import { Suspense } from "react";
import JobView from "@/components/JobView";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <JobView />
    </Suspense>
  );
}
