import { useEffect, useState, type ReactNode } from "react";
import { fetchAthleteGuidedWorkouts } from "@sport-app/api-client";
import {
  captureInviteCodeFromUrl,
  isAthleteOnboardingComplete,
  readPendingInviteCode,
  ROLE_LABELS,
  SESSION_HISTORY_DAYS,
  type AthleteUpcomingSession,
  type GuidedWorkout,
} from "@sport-app/shared";
import {
  AppShell,
  AthleteOnboarding,
  AthleteQuickActions,
  AthleteSettings,
  AthleteWeekProgressPanel,
  AthleteWorkoutsPanel,
  AuthScreen,
  BottomNav,
  BottomNavIconAdd,
  BottomNavIconHome,
  BottomNavIconSettings,
  isThemePreviewMode,
  PwaInstallBanner,
  PwaNotificationBanner,
  ThemePreview,
  useAuthSession,
  usePendingCoachInvite,
  PullToRefresh,
  useAthleteSessionsStats,
  WorkoutsCompletedBadge,
  type AthleteQuickActionId,
  type AthleteSettingsView,
} from "@sport-app/ui";
import { WhoopOAuthListener } from "./components/WhoopOAuthListener";
import { AthleteDataTabPanel } from "./components/AthleteDataTabPanel";
import { AthleteNutritionPanel } from "./components/AthleteNutritionPanel";
import { AthleteChatPanel } from "./components/AthleteChatPanel";
import { BottomNavIconData } from "./components/BottomNavIconData";
import { WhoopSettingsPanel } from "./components/WhoopSettingsPanel";
import { AthleteUpcomingSessionsPanel } from "./components/AthleteUpcomingSessionsPanel";
import { AthleteLastSessionPanel } from "./components/AthleteLastSessionPanel";
import { AthleteAddWorkoutModal } from "./components/AthleteAddWorkoutModal";
import { AthleteHallOfFamePanel } from "./components/AthleteHallOfFamePanel";
import { AthleteStreakPanel } from "./components/AthleteStreakPanel";
import { GuidedWorkoutPlayer, type GuidedPlanSummary } from "./components/GuidedWorkoutPlayer";
import "./components/whoop.css";

type AthleteTab = "home" | "data" | "settings";
type HomeOverlay = AthleteQuickActionId | null;

const HOME_OVERLAY_TITLES: Record<Exclude<HomeOverlay, null>, string> = {
  "hall-of-fame": "Зал славы",
  nutrition: "Питание",
  workouts: "Тренировки",
  assistant: "Ассистент",
};

const TAB_TITLES: Record<AthleteTab, string | ((name: string) => string)> = {
  home: (name) => `Привет, ${name}!`,
  data: "Данные",
  settings: "Настройки",
};

async function openPlannedWorkout(
  session: AthleteUpcomingSession,
  setWorkout: (workout: GuidedWorkout | null) => void,
  setPlan: (plan: GuidedPlanSummary | null) => void,
): Promise<void> {
  if (!session.guided_workout_id) return;
  let workouts: GuidedWorkout[];
  try {
    workouts = await fetchAthleteGuidedWorkouts();
  } catch {
    return;
  }
  const workout = workouts.find((item) => item.id === session.guided_workout_id);
  if (!workout) return;
  setPlan({
    activityName: session.activity_name ?? workout.title,
    durationMin: session.duration_min,
    metValue: session.met_value ?? null,
    caloriesKcal: session.calories_kcal ?? null,
    activityTypeId: session.activity_type_id ?? null,
    occurrenceDate: session.occurrence_date,
    startTime: session.start_time,
  });
  setWorkout(workout);
}

export default function App() {
  const { user, setUser, checking, logout } = useAuthSession("athlete");
  const [showThemes, setShowThemes] = useState(isThemePreviewMode());
  const [tab, setTab] = useState<AthleteTab>(() => {
    const whoop = new URLSearchParams(window.location.search).get("whoop");
    return whoop ? "data" : "home";
  });
  const [addWorkoutOpen, setAddWorkoutOpen] = useState(false);
  const [guidedWorkout, setGuidedWorkout] = useState<GuidedWorkout | null>(null);
  const [guidedPlan, setGuidedPlan] = useState<GuidedPlanSummary | null>(null);
  const [homeOverlay, setHomeOverlay] = useState<HomeOverlay>(null);
  const [settingsView, setSettingsView] = useState<AthleteSettingsView>("settings");
  const [weekProgressRefreshKey, setWeekProgressRefreshKey] = useState(0);
  const [openWeightFormSignal, setOpenWeightFormSignal] = useState(0);
  const [returnToWorkoutAfterWeight, setReturnToWorkoutAfterWeight] = useState(false);
  const [pendingInviteCode, setPendingInviteCode] = useState<string | null>(() => readPendingInviteCode());

  useEffect(() => {
    const code = captureInviteCodeFromUrl();
    if (code) setPendingInviteCode(code);
  }, []);

  const onboardingComplete = Boolean(user && isAthleteOnboardingComplete(user.athlete_profile));
  const { joining, notice, coachesRefreshKey, error: inviteError } = usePendingCoachInvite(onboardingComplete);
  const {
    sessionsCompleted,
    loading: sessionsStatsLoading,
    refresh: refreshSessionsStats,
    setSessionsCompleted,
  } = useAthleteSessionsStats(onboardingComplete);

  if (showThemes) {
    return <ThemePreview onClose={() => setShowThemes(false)} />;
  }

  let content: ReactNode;

  if (checking) {
    content = (
      <div className="auth-screen">
        <div className="auth-screen__bg" />
        <div className="auth-screen__content" style={{ justifyContent: "center", alignItems: "center" }}>
          <p className="text-muted">Загрузка…</p>
        </div>
      </div>
    );
  } else if (!user) {
    content = (
      <AuthScreen
        role="athlete"
        roleLabel={ROLE_LABELS.athlete}
        tagline={"Тренировки с тренером\nПрогресс который мотивирует"}
        inviteHint={
          pendingInviteCode
            ? "Тренер пригласил тебя. Зарегистрируйся — мы сразу свяжем вас."
            : undefined
        }
        pendingInviteCode={pendingInviteCode}
        onAuthenticated={(u) => setUser(u)}
      />
    );
  } else if (!isAthleteOnboardingComplete(user.athlete_profile)) {
    content = (
      <AthleteOnboarding
        displayName={user.athlete_profile?.display_name ?? ROLE_LABELS.athlete}
        onComplete={(updated) => setUser(updated)}
      />
    );
  } else {
    const displayName = user.athlete_profile?.display_name ?? ROLE_LABELS.athlete.toLowerCase();
    const navItems = [
      {
        id: "home",
        label: "Главная",
        icon: <BottomNavIconHome />,
      },
      {
        id: "data",
        label: "Данные",
        icon: <BottomNavIconData />,
      },
      {
        id: "settings",
        label: "Настройки",
        icon: <BottomNavIconSettings />,
      },
    ];

    const titleEntry = TAB_TITLES[tab];
    const title =
      tab === "home" && guidedWorkout
        ? (guidedPlan?.activityName ?? guidedWorkout.title)
        : tab === "home" && homeOverlay
          ? HOME_OVERLAY_TITLES[homeOverlay]
          : tab === "settings" && settingsView === "my-plan"
            ? "Мой план"
            : typeof titleEntry === "function"
              ? titleEntry(displayName)
              : titleEntry;
    const shellSubtitle =
      tab === "home" && homeOverlay === "workouts" && !guidedWorkout
        ? `*последние ${SESSION_HISTORY_DAYS} дн`
        : undefined;
    const onShellBack =
      tab === "home" && guidedWorkout
        ? () => {
            setGuidedWorkout(null);
            setGuidedPlan(null);
          }
        : tab === "home" && homeOverlay
          ? () => setHomeOverlay(null)
          : tab === "settings" && settingsView === "my-plan"
            ? () => setSettingsView("settings")
            : undefined;

    content = (
      <>
        <WhoopOAuthListener />
        <AppShell
          className="app-shell--athlete"
          title={title}
          subtitle={shellSubtitle}
          onBack={onShellBack}
          contentKey={
            guidedWorkout
              ? `home-guided-${guidedWorkout.id}`
              : homeOverlay
                ? `home-${homeOverlay}`
                : tab === "settings"
                  ? `settings-${settingsView}`
                  : tab
          }
          headerEnd={
            <WorkoutsCompletedBadge count={sessionsCompleted} animate={!sessionsStatsLoading} />
          }
          bottomNav={
            <BottomNav
              items={navItems}
              activeId={tab}
              showLabels
              onChange={(id) => {
                const next = id as AthleteTab;
                if (next === "home") {
                  setHomeOverlay(null);
                }
                setGuidedWorkout(null);
                setGuidedPlan(null);
                if (next !== "settings") {
                  setSettingsView("settings");
                }
                setTab(next);
              }}
              action={{
                id: "add-activity",
                label: "Добавить активность",
                icon: <BottomNavIconAdd />,
                active: addWorkoutOpen,
                onClick: () => setAddWorkoutOpen(true),
              }}
            />
          }
        >
          {tab === "home" && guidedWorkout ? (
            <GuidedWorkoutPlayer
              workout={guidedWorkout}
              plan={guidedPlan}
              onClose={() => {
                setGuidedWorkout(null);
                setGuidedPlan(null);
              }}
              onPlanLogged={() => {
                void refreshSessionsStats();
                setWeekProgressRefreshKey((value) => value + 1);
              }}
            />
          ) : tab === "home" ? (
            homeOverlay === "hall-of-fame" ? (
              <AthleteHallOfFamePanel />
            ) : homeOverlay === "nutrition" ? (
              <AthleteNutritionPanel />
            ) : homeOverlay === "workouts" ? (
              <AthleteWorkoutsPanel
                refreshKey={sessionsCompleted}
                onStartGuided={(workout) => {
                  setGuidedPlan(null);
                  setGuidedWorkout(workout);
                }}
              />
            ) : homeOverlay === "assistant" ? (
              <AthleteChatPanel />
            ) : (
              <PullToRefresh
                onRefresh={async () => {
                  await refreshSessionsStats();
                  setWeekProgressRefreshKey((value) => value + 1);
                }}
              >
                {joining ? <p className="invite-banner invite-banner--info">Подключаем тренера…</p> : null}
                {notice ? <p className="invite-banner invite-banner--success">{notice}</p> : null}
                {inviteError ? <p className="invite-banner invite-banner--error">{inviteError}</p> : null}
                <AthleteWeekProgressPanel
                  refreshKey={`${coachesRefreshKey}-${weekProgressRefreshKey}-${sessionsCompleted}`}
                />
                <AthleteStreakPanel
                  refreshKey={`${coachesRefreshKey}-${weekProgressRefreshKey}-${sessionsCompleted}`}
                  onOpenHallOfFame={() => setHomeOverlay("hall-of-fame")}
                />
                <AthleteQuickActions onAction={setHomeOverlay} />
                <AthleteUpcomingSessionsPanel
                  refreshKey={coachesRefreshKey > 0 ? String(coachesRefreshKey) : undefined}
                  onOpenGuided={(session) => {
                    void openPlannedWorkout(session, setGuidedWorkout, setGuidedPlan);
                  }}
                />
                <AthleteLastSessionPanel refreshKey={sessionsCompleted} />
              </PullToRefresh>
            )
          ) : null}
          {tab === "data" ? (
            <AthleteDataTabPanel
              openWeightFormSignal={openWeightFormSignal}
              onWeightMeasurementAdded={() => {
                if (returnToWorkoutAfterWeight) {
                  setReturnToWorkoutAfterWeight(false);
                  setAddWorkoutOpen(true);
                }
              }}
            />
          ) : null}
          {tab === "settings" ? (
            <AthleteSettings
              user={user}
              onUserUpdated={setUser}
              onOpenThemes={() => setShowThemes(true)}
              onLogout={logout}
              whoopSection={<WhoopSettingsPanel />}
              view={settingsView}
              onViewChange={setSettingsView}
              onPlanSaved={() => setWeekProgressRefreshKey((value) => value + 1)}
            />
          ) : null}
        </AppShell>
        <AthleteAddWorkoutModal
          open={addWorkoutOpen}
          refreshKey={coachesRefreshKey > 0 ? String(coachesRefreshKey) : undefined}
          onClose={() => setAddWorkoutOpen(false)}
          onGoToWeightData={() => {
            setAddWorkoutOpen(false);
            setReturnToWorkoutAfterWeight(true);
            setOpenWeightFormSignal((value) => value + 1);
            setTab("data");
          }}
          onWorkoutAdded={(count) => {
            setSessionsCompleted(count);
            setWeekProgressRefreshKey((value) => value + 1);
          }}
        />
      </>
    );
  }

  return (
    <>
      {content}
      {user ? <PwaInstallBanner appName="Атлет" /> : null}
      {user && onboardingComplete ? <PwaNotificationBanner /> : null}
      {!checking && !user ? (
        <button
          type="button"
          onClick={() => setShowThemes(true)}
          style={{
            position: "fixed",
            bottom: "max(var(--space-4), var(--safe-bottom))",
            right: "max(var(--space-4), var(--safe-right))",
            zIndex: 100,
            padding: "var(--space-2) var(--space-4)",
            fontSize: "var(--text-xs)",
            fontWeight: "var(--font-semibold)",
            color: "var(--color-text-muted)",
            background: "var(--color-surface)",
            border: "1px solid var(--color-border)",
            borderRadius: "var(--radius-full)",
            cursor: "pointer",
            opacity: 0.85,
          }}
        >
          🎨 Темы
        </button>
      ) : null}
    </>
  );
}
