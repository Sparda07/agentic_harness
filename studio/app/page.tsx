import { Suspense } from "react";
import CommandView from "@/components/CommandView";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <CommandView />
    </Suspense>
  );
}
