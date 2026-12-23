import type { ReactNode } from "react";
import { Route, Routes } from "react-router";

import { AuthProvider } from "./auth/AuthProvider";
import { RequireAuth } from "./auth/RequireAuth";
import { RequireRole } from "./auth/RequireRole";
import { CustomersPage } from "./features/customers/CustomersPage";
import { OrderDetailPage } from "./features/orders/OrderDetailPage";
import { OrdersPage } from "./features/orders/OrdersPage";
import { ParkingsPage } from "./features/parkings/ParkingsPage";
import { RegistersPage } from "./features/registers/RegistersPage";
import { AppLayout } from "./layout/AppLayout";
import { NAV_SECTIONS } from "./layout/navigation";
import { DashboardPage } from "./pages/DashboardPage";
import { ForbiddenPage } from "./pages/ForbiddenPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { PlaceholderPage } from "./pages/PlaceholderPage";
import { PwaNotices } from "./pwa/PwaNotices";

/** Views that are built; every other navigation item shows a placeholder for now. */
const PAGES: Partial<Record<string, ReactNode>> = {
  "/orders": <OrdersPage />,
  "/customers": <CustomersPage />,
  "/registers": <RegistersPage />,
  "/parkings": <ParkingsPage />,
};

/** Routes only. The router itself is provided by main.tsx (or by tests). `/login` is the only public route. */
export function App() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<RequireAuth />}>
          <Route element={<AppLayout />}>
            <Route index element={<DashboardPage />} />
            {NAV_SECTIONS.flatMap((section) => section.items.map((item) => ({ item, roles: section.roles }))).map(
              ({ item, roles }) => {
                const page = PAGES[item.path] ?? <PlaceholderPage titleKey={item.labelKey} />;
                return (
                  <Route
                    key={item.path}
                    path={item.path}
                    element={
                      roles ? (
                        <RequireRole roles={roles} fallback={<ForbiddenPage />}>
                          {page}
                        </RequireRole>
                      ) : (
                        page
                      )
                    }
                  />
                );
              },
            )}
            <Route path="/orders/:orderId" element={<OrderDetailPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
      <PwaNotices />
    </AuthProvider>
  );
}
