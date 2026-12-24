import { Suspense } from "react";
import LibraryView from "@/components/LibraryView";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <LibraryView />
    </Suspense>
  );
}
