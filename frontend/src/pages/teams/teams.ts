// backend: app/modules/teams/schemas.py Competition ile aynı olmalı
export const COMPETITIONS = ["TÜBİTAK", "TEKNOFEST", "Diğer"] as const;
export type Competition = (typeof COMPETITIONS)[number];
