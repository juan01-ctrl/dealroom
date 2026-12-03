export const deliverableNames: Record<string, string> = {
  instagram_reel: "Instagram Reel", instagram_story: "Instagram Story",
  stories_set_of_three: "Stories set of three", tiktok_video: "TikTok video",
  youtube_integration: "YouTube integration", youtube_dedicated_video: "Dedicated YouTube video",
  youtube_short: "YouTube Short", twitch_mention: "Twitch mention",
};

export function usd(amount: string) {
  const [major, cents = ""] = amount.split(".");
  return `USD ${major.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${cents.padEnd(2, "0")}`;
}

