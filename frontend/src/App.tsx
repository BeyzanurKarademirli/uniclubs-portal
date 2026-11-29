import { AuthProvider, type User } from "./auth/AuthContext";
import AppRoutes from "./routes/AppRoutes";

export default function App({ initialUser }: { initialUser?: User | null }) {
  return (
    <AuthProvider initialUser={initialUser}>
      <AppRoutes />
    </AuthProvider>
  );
}
