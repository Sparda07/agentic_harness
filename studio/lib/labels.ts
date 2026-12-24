// Bangla labels for the UI. Technical terms stay in English where people use them that way.

export const JOB_STATUS: Record<string, string> = {
  queued: "অপেক্ষায়", running: "চলছে", needs_review: "রিভিউ বাকি", completed: "সম্পন্ন",
  partially_failed: "আংশিক ব্যর্থ", failed: "ব্যর্থ", cancelling: "বাতিল হচ্ছে", cancelled: "বাতিল",
};

export const DELIVERABLE_STATUS: Record<string, string> = {
  generating: "তৈরি হচ্ছে", editing: "আবার তৈরি হচ্ছে", pending_review: "রিভিউ বাকি", approved: "অনুমোদিত",
  rejected: "বাদ দেওয়া", failed: "ব্যর্থ", cancelled: "বাতিল", qc_failed: "QC ব্যর্থ",
};

export const TASK_TYPE: Record<string, string> = {
  "plan.concepts": "আইডিয়া (Concepts)", "plan.details": "লেখা (Copy)", "plan.repair": "লেখা ঠিক করা",
  "image.background": "ছবি (Background)", "image.compose": "ডিজাইন (Template)", "qc.image": "মান যাচাই (QC)",
};

export const TASK_STATUS: Record<string, string> = {
  waiting: "অপেক্ষায়", queued: "লাইনে", running: "চলছে", retry_wait: "আবার চেষ্টা হবে", succeeded: "হয়েছে",
  failed: "ব্যর্থ", cancelled: "বাতিল", cancelling: "বাতিল হচ্ছে",
};

export const CHECK: Record<string, string> = {
  picture_not_blank: "ছবি ঠিক আছে (ফাঁকা নয়)", decodes: "ফাইল খোলে", exact_size: "সঠিক সাইজ",
  logo_present: "লোগো আছে", text_fits: "লেখা জায়গায় ধরেছে", banned_words: "নিষিদ্ধ শব্দ নেই",
  brand_palette: "ব্র্যান্ডের রঙ", picture_quality: "ছবির মান (আপনি দেখে নিন)", generation: "তৈরি করা",
};

export const FLAG_ACTION: Record<string, string> = {
  edit: "লেখা এডিট করুন", rerender: "আবার রেন্ডার করুন", regenerate: "নতুন ছবি বানান",
};

export const OBJECTIVE: Record<string, string> = {
  awareness: "পরিচিতি (Awareness)", engagement: "এনগেজমেন্ট", leads: "লিড / আগ্রহী শিক্ষার্থী",
  sales: "বিক্রি", event_signups: "ইভেন্ট রেজিস্ট্রেশন",
};

export const LANGUAGE: Record<string, string> = { bn: "বাংলা", en: "English", both: "বাংলা + English" };

export const PLATFORM: Record<string, string> = { facebook: "Facebook", instagram: "Instagram", linkedin: "LinkedIn" };

export const EVENT: Record<string, string> = {
  job_created: "কাজ শুরু হলো", task_started: "ধাপ শুরু", task_succeeded: "ধাপ শেষ", task_failed: "ধাপ ব্যর্থ",
  task_waiting: "অপেক্ষা করছে", task_progress: "অগ্রগতি", deliverable_ready: "পোস্ট রিভিউর জন্য তৈরি",
  deliverable_regenerating: "আবার তৈরি হচ্ছে", deliverable_edited: "লেখা বদলানো হলো",
  deliverable_approved: "অনুমোদিত", deliverable_rejected: "বাদ দেওয়া হলো", job_completed: "কাজ শেষ",
  job_cancelling: "বাতিল হচ্ছে", plan_submitted: "নিজের লেখা জমা হলো", deliverables_added: "নতুন বিকল্প যোগ হলো",
};

export const FIELD: Record<string, string> = {
  brand_id: "ব্র্যান্ড", product: "প্রোডাক্ট / সার্ভিস", objective: "উদ্দেশ্য", audience: "কাদের জন্য",
  platforms: "প্ল্যাটফর্ম", language: "ভাষা", tone: "টোন", message: "মূল বার্তা", cta: "CTA (কী করতে বলবেন)",
  locked_text: "হুবহু লেখা (Locked text)", visual_source: "ছবির উৎস", post_count: "কয়টি পোস্ট",
  headline: "হেডলাইন", subline: "সাবলাইন", caption: "ক্যাপশন", hashtags: "হ্যাশট্যাগ", override_reason: "কারণ",
};

export function tone(status: string): string {
  if (["needs_review", "pending_review", "queued", "waiting", "retry_wait"].includes(status)) return "amber";
  if (["running", "generating", "editing", "cancelling"].includes(status)) return "blue";
  if (["completed", "approved", "succeeded"].includes(status)) return "green";
  if (["failed", "partially_failed", "rejected"].includes(status)) return "red";
  return "gray";
}
