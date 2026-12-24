import { Suspense } from "react";
import BrandView from "@/components/BrandView";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <BrandView />
    </Suspense>
  );
}
