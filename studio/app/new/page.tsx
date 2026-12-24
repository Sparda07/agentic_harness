import { Suspense } from "react";
import BriefForm from "@/components/BriefForm";
import { Spinner } from "@/components/ui";

export default function Page() {
  return (
    <Suspense fallback={<Spinner />}>
      <BriefForm />
    </Suspense>
  );
}
