import { Route, Routes } from "react-router";
import Layout from "../components/Layout";
import AttendancePage from "../pages/clubAdmin/AttendancePage";
import ClubAnalyticsPage from "../pages/clubAdmin/ClubAnalyticsPage";
import ClubInboxPage from "../pages/messages/ClubInboxPage";
import MessagesPage from "../pages/messages/MessagesPage";
import ClubAnnouncementsPage from "../pages/clubAdmin/ClubAnnouncementsPage";
import ClubEventsPage from "../pages/clubAdmin/ClubEventsPage";
import ClubMeetingsPage from "../pages/clubAdmin/ClubMeetingsPage";
import ClubMembersPage from "../pages/clubAdmin/ClubMembersPage";
import ClubOverviewPage from "../pages/clubAdmin/ClubOverviewPage";
import HomePage from "../pages/HomePage";
import { ForbiddenPage, NotFoundPage } from "../pages/ErrorPages";
import CertificateVerifyPage from "../pages/CertificateVerifyPage";
import ClubDetailPage from "../pages/ClubDetailPage";
import DashboardPage from "../pages/DashboardPage";
import ProfilePage from "../pages/ProfilePage";
import TeamDetailPage from "../pages/teams/TeamDetailPage";
import TeamListPage from "../pages/teams/TeamListPage";
import TeamNewPage from "../pages/teams/TeamNewPage";
import EventArchivePage from "../pages/EventArchivePage";
import EventDetailPage from "../pages/EventDetailPage";
import EventListPage from "../pages/EventListPage";
import ClubListPage from "../pages/ClubListPage";
import ForgotPasswordPage from "../pages/ForgotPasswordPage";
import ResetPasswordPage from "../pages/ResetPasswordPage";
import VerifyEmailPage from "../pages/VerifyEmailPage";
import LoginPage from "../pages/LoginPage";
import RegisterPage from "../pages/RegisterPage";
import AnnouncementsPage from "../pages/AnnouncementsPage";
import EventRegisterPage from "../pages/EventRegisterPage";
import CheckInPage from "../pages/CheckInPage";
import NotificationsPage from "../pages/NotificationsPage";
import PrivacyPage from "../pages/legal/PrivacyPage";
import SystemAuditPage from "../pages/systemAdmin/SystemAuditPage";
import SystemClubsPage from "../pages/systemAdmin/SystemClubsPage";
import SystemReportsPage from "../pages/systemAdmin/SystemReportsPage";
import SystemEventsPage from "../pages/systemAdmin/SystemEventsPage";
import SystemOverviewPage from "../pages/systemAdmin/SystemOverviewPage";
import SystemStudentsPage from "../pages/systemAdmin/SystemStudentsPage";
import { GuestOnlyRoute, ProtectedRoute } from "./ProtectedRoute";
import type { Role } from "../auth/AuthContext";

// Rotalar: doküman Bölüm 14, "Ön yüz rotaları".
const LOGGED_IN: Role[] = ["student", "club_manager", "admin"];

export default function AppRoutes() {
  return (
    <Routes>
      <Route element={<Layout />}>
        {/* Genel: herkes */}
        <Route index element={<HomePage />} />
        <Route path="clubs" element={<ClubListPage />} />
        <Route path="clubs/:id" element={<ClubDetailPage />} />
        <Route path="events" element={<EventListPage />} />
        <Route path="events/archive" element={<EventArchivePage />} />
        <Route path="events/:id" element={<EventDetailPage />} />
        <Route path="announcements" element={<AnnouncementsPage />} />
        <Route path="teams" element={<TeamListPage />} />
        <Route path="teams/:id" element={<TeamDetailPage />} />
        <Route path="privacy" element={<PrivacyPage />} />
        <Route path="certificates/verify" element={<CertificateVerifyPage />} />
        <Route path="certificates/verify/:code" element={<CertificateVerifyPage />} />

        {/* Parola sıfırlama: herkese açık (e-postadaki bağlantı oturum açıkken de çalışır) */}
        <Route path="forgot-password" element={<ForgotPasswordPage />} />
        <Route path="reset-password" element={<ResetPasswordPage />} />
        {/* E-posta doğrulama (D-023): kayıt ve e-posta değişimi bağlantısı, oturum açıkken de */}
        <Route path="verify-email" element={<VerifyEmailPage />} />

        {/* Kimlik: yalnızca ziyaretçi */}
        <Route element={<GuestOnlyRoute />}>
          <Route path="login" element={<LoginPage />} />
          <Route path="register" element={<RegisterPage />} />
        </Route>

        {/* Öğrenci: giriş yapmış her kullanıcı */}
        <Route element={<ProtectedRoute roles={LOGGED_IN} />}>
          <Route path="dashboard" element={<DashboardPage />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="messages" element={<MessagesPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="events/:id/check-in" element={<CheckInPage />} />
          {/* Etkinlik kayıt QR'ı buraya yönlendirir (backend: attendance.registration_qr_png) */}
          <Route path="events/:id/register" element={<EventRegisterPage />} />
          <Route path="teams/new" element={<TeamNewPage />} />
        </Route>

        {/* Kulüp paneli */}
        <Route path="club-admin" element={<ProtectedRoute roles={["club_manager"]} />}>
          <Route index element={<ClubOverviewPage />} />
          <Route path="events" element={<ClubEventsPage />} />
          <Route path="events/:id/attendance" element={<AttendancePage />} />
          <Route path="members" element={<ClubMembersPage />} />
          <Route path="announcements" element={<ClubAnnouncementsPage />} />
          <Route path="meetings" element={<ClubMeetingsPage />} />
          <Route path="messages" element={<ClubInboxPage />} />
          <Route path="analytics" element={<ClubAnalyticsPage />} />
        </Route>

        {/* Sistem paneli */}
        <Route path="system-admin" element={<ProtectedRoute roles={["admin"]} />}>
          <Route index element={<SystemOverviewPage />} />
          <Route path="clubs" element={<SystemClubsPage />} />
          <Route path="events" element={<SystemEventsPage />} />
          <Route path="students" element={<SystemStudentsPage />} />
          <Route path="reports" element={<SystemReportsPage />} />
          <Route path="audit" element={<SystemAuditPage />} />
        </Route>

        <Route path="403" element={<ForbiddenPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
