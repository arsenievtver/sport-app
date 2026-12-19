import { useState, type ReactNode } from "react";
import { ROLE_LABELS } from "@sport-app/shared";
import {
  AppShell,
  AuthScreen,
  BottomNav,
  BottomNavIconAssistant,
  BottomNavIconAthletes,
  BottomNavIconHome,
  BottomNavIconSchedule,
  BottomNavIconSettings,
  CoachAthletesPanel,
  CoachChatPanel,
  CoachHomePanel,
  CoachSchedulePanel,
  CoachSettings,
  type CoachSettingsView,
  PwaInstallBanner,
  useAuthSession,
} from "@sport-app/ui";
import { getAthleteAppUrl } from "./athlete-app-url";

type CoachTab = "home" | "schedule" | "athletes" | "settings";

export default function App() {
  const { user, setUser, checking, logout } = useAuthSession("coach");
  const [tab, setTab] = useState<CoachTab>("home");
  const [athleteProfileId, setAthleteProfileId] = useState<string | null>(null);
  const [settingsView, setSettingsView] = useState<CoachSettingsView>("settings");
  const [assistantOpen, setAssistantOpen] = useState(false);
  const [chatResetKey, setChatResetKey] = useState(0);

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
        role="coach"
        roleLabel={ROLE_LABELS.coach}
        tagline={"Клиенты, программы и связь\nВсё в одном месте"}
        allowRegister={false}
        onAuthenticated={(u) => setUser(u)}
      />
    );
  } else {
    const coachName = user.coach_profile?.display_name ?? ROLE_LABELS.coach;
    const navItems = [
      {
        id: "home",
        label: "Главная",
        icon: <BottomNavIconHome />,
      },
      {
        id: "schedule",
        label: "Расписание",
        icon: <BottomNavIconSchedule />,
      },
      {
        id: "athletes",
        label: "Атлеты",
        icon: <BottomNavIconAthletes />,
      },
      {
        id: "settings",
        label: "Настройки",
        icon: <BottomNavIconSettings />,
      },
    ];

    const title = assistantOpen
      ? "Помощник"
      : tab === "home"
        ? `Привет, ${coachName}!`
        : tab === "schedule"
          ? "Расписание"
          : tab === "athletes"
            ? "Атлеты"
            : settingsView === "workouts"
              ? "Мои тренировки"
              : settingsView === "guided"
                ? "Ленты тренировок"
                : settingsView === "invite"
                  ? "Пригласить атлета"
                  : "Настройки";

    content = (
      <AppShell
        title={title}
        contentKey={assistantOpen ? `assistant-${chatResetKey}` : tab}
        className={tab === "schedule" && !assistantOpen ? "app-shell--schedule-landscape" : undefined}
        onBack={assistantOpen ? () => setAssistantOpen(false) : undefined}
        headerEnd={
          assistantOpen ? (
            <button
              type="button"
              className="coach-chat__clear"
              onClick={() => setChatResetKey((value) => value + 1)}
            >
              Очистить
            </button>
          ) : undefined
        }
        bottomNav={
          assistantOpen ? undefined : (
            <BottomNav
              items={navItems}
              activeId={tab}
              onChange={(id) => {
                const next = id as CoachTab;
                setAssistantOpen(false);
                setTab(next);
                if (next !== "settings") {
                  setSettingsView("settings");
                }
              }}
              action={{
                id: "assistant",
                label: "Помощник",
                icon: <BottomNavIconAssistant />,
                active: assistantOpen,
                onClick: () => {
                  setAssistantOpen(true);
                  setSettingsView("settings");
                },
              }}
            />
          )
        }
      >
        {assistantOpen ? (
          <CoachChatPanel key={chatResetKey} />
        ) : tab === "home" ? (
          <CoachHomePanel
            onOpenAthlete={(athleteId) => {
              setAthleteProfileId(athleteId);
              setTab("athletes");
            }}
          />
        ) : tab === "schedule" ? (
          <CoachSchedulePanel />
        ) : tab === "athletes" ? (
          <CoachAthletesPanel
            initialProfileId={athleteProfileId}
            onInitialProfileHandled={() => setAthleteProfileId(null)}
          />
        ) : (
          <CoachSettings
            user={user}
            athleteAppBaseUrl={getAthleteAppUrl()}
            onUserUpdated={setUser}
            onLogout={logout}
            onViewChange={setSettingsView}
          />
        )}
      </AppShell>
    );
  }

  return (
    <>
      {content}
      <PwaInstallBanner appName={ROLE_LABELS.coach} />
    </>
  );
}
