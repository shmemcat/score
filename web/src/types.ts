export type PresetId =
  | "hearts"
  | "hand_and_foot"
  | "golf"
  | "clear_the_deck"
  | "bespoke";

export type WinDirection = "highest" | "lowest";
export type ScoringMode = "individual" | "teams";

export interface AccountUser {
  id: string;
  name: string;
  username?: string;
  email?: string;
  profile_icon?: string;
}

export interface AccountSessionResponse {
  user: AccountUser | null;
  csrf_token: string;
}

export interface PresetInfo {
  id: PresetId;
  label: string;
  description: string;
  locked: boolean;
  winDirection: WinDirection;
  targetScore: number | null;
  roundLimit: number | null;
  startingScore: number;
  allowTeams: boolean;
  defaultScoringMode: ScoringMode;
  roundLabel: string;
}

export interface ColumnMember {
  id: string;
  name: string;
  profileIcon: string;
  offline: boolean;
  isHost: boolean;
  isYou: boolean;
  signedIn: boolean;
}

export interface ColumnView {
  id: string;
  name: string;
  color: string;
  members: ColumnMember[];
  total: number;
  rank: number;
  canEdit: boolean;
  openingMeld?: number;
  catchUpDraw?: boolean;
}

export interface RoundScoreEntry {
  value: number;
  rawScore?: number;
  baseScore?: number;
  cardScore?: number;
  wentOut?: boolean;
  golfSetPenalty?: number;
  shotMoon?: boolean;
}

export interface RoundView {
  number: number;
  scores: Record<string, RoundScoreEntry>;
  passDirection?: string;
  warning?: string | null;
}

export interface StandingView {
  columnId: string;
  name: string;
  color: string;
  total: number;
  rank: number;
  order: number;
  openingMeld?: number;
  catchUpDraw?: boolean;
}

export interface ClaimableSeat {
  memberId: string;
  name: string;
  columnName: string;
}

export interface LobbySettings {
  winDirection: WinDirection;
  targetScore: number | null;
  roundLimit: number | null;
  startingScore: number;
  scoringMode: ScoringMode;
  roundLabel: string;
  lockedRules: boolean;
  selfOnlyLock: boolean;
}

export interface LobbyView {
  id: string;
  code: string;
  status: "active" | "finished" | "closed";
  closedReason: string | null;
  preset: PresetId;
  presetLabel: string;
  title: string;
  settings: LobbySettings;
  revision: number;
  columns: ColumnView[];
  rounds: RoundView[];
  standings: StandingView[];
  winners: string[];
  endCondition: {
    met: boolean;
    reason: string | null;
  };
  claimableSeats: ClaimableSeat[];
  me: {
    memberId: string;
    name: string;
    isHost: boolean;
    columnId: string | null;
  } | null;
  activeMemberCount: number;
  createdAt: string;
  updatedAt: string;
  finishedAt: string | null;
}

export interface OpenLobbySummary {
  id: string;
  code: string;
  preset: PresetId;
  presetLabel: string;
  title: string;
  scoringMode: ScoringMode;
  playerCount: number;
  roundCount: number;
  roundLabel: string;
  isHost: boolean;
  updatedAt: string;
}

export interface PresetStatSummary {
  preset: PresetId;
  label: string;
  winDirection: WinDirection | null;
  gamesPlayed: number;
  wins: number;
  winRate: number;
  bestScore: number | null;
}

export interface UserStatsResponse {
  user: {
    id: string;
    username: string;
    profileIcon: string;
  };
  overall: {
    gamesPlayed: number;
    wins: number;
    winRate: number;
  };
  byPreset: PresetStatSummary[];
}
