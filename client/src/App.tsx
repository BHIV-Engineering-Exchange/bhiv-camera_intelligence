import React from 'react'
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

import { AuthProvider } from '@/context/AuthContext'
import ProtectedRoute from '@/components/auth/ProtectedRoute'
import DashboardLayout from '@/components/layout/DashboardLayout'

import Login from '@/pages/Login'
import Overview from '@/pages/Overview'
import Cameras from '@/pages/Cameras'
import Locations from '@/pages/Locations'
import Workstations from '@/pages/Workstations'
import { Employees } from '@/pages/Employees'
import { FaceEnrollment } from '@/pages/FaceEnrollment'
import LiveMonitoring from '@/pages/LiveMonitoring'
import { EventsAlerts } from '@/pages/EventsAlerts'
import { AIEngine } from '@/pages/AIEngine'
import { Settings } from '@/pages/Settings'

// Create TanStack Query client
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 1000 * 30, // 30 seconds
      refetchOnWindowFocus: false,
      retry: 1,
    },
  },
})

export const App: React.FC = () => {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <Routes>
            {/* Public Authentication Route */}
            <Route path="/login" element={<Login />} />

            {/* Protected Enterprise Dashboard Routes */}
            <Route element={<ProtectedRoute />}>
              <Route element={<DashboardLayout />}>
                <Route path="/" element={<Overview />} />
                <Route path="/live" element={<LiveMonitoring />} />
                <Route path="/cameras" element={<Cameras />} />
                <Route path="/employees" element={<Employees />} />
                <Route path="/enrollment" element={<FaceEnrollment />} />
                <Route path="/locations" element={<Locations />} />
                <Route path="/workstations" element={<Workstations />} />
                <Route path="/events" element={<EventsAlerts />} />
                <Route path="/ai-engine" element={<AIEngine />} />
                <Route path="/settings" element={<Settings />} />
              </Route>
            </Route>

            {/* Catch-all redirect */}
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
}

export default App
