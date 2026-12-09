import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { authApi } from '../api/auth';
import {
  Lock,
  Mail,
  Eye,
  EyeOff,
  AlertCircle,
  Leaf,
  ArrowRight,
  Loader2,
  ShieldCheck,
} from 'lucide-react';

const VALID_EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export const LoginPage: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const { login, devLogin, error: authError, clearError } = useAuth();

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [devModeActive, setDevModeActive] = useState(false);

  const from = (location.state as any)?.from?.pathname || '/events';

  useEffect(() => {
    let mounted = true;
    async function loadAuthMode() {
      if (typeof authApi.getDevStatus !== 'function') {
        return;
      }
      try {
        const statusRes = await authApi.getDevStatus();
        if (mounted && statusRes?.development_login_enabled === true) {
          setDevModeActive(true);
        }
      } catch {
        // Default strictly to standard production authentication UX
        if (mounted) {
          setDevModeActive(false);
        }
      }
    }
    loadAuthMode();
    return () => {
      mounted = false;
    };
  }, []);

  const validateCredentialsInput = (): { trimmedEmail: string; valid: boolean } => {
    const trimmedEmail = email.trim();
    if (!trimmedEmail) {
      setFormError('Please enter your email address.');
      return { trimmedEmail, valid: false };
    }
    if (!VALID_EMAIL_REGEX.test(trimmedEmail)) {
      setFormError('Please enter a valid email address.');
      return { trimmedEmail, valid: false };
    }
    if (!password || !password.trim()) {
      setFormError('Please enter your password.');
      return { trimmedEmail, valid: false };
    }
    return { trimmedEmail, valid: true };
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    clearError();
    setFormError(null);

    const { trimmedEmail, valid } = validateCredentialsInput();
    if (!valid) return;

    try {
      setIsSubmitting(true);
      try {
        await login({ email: trimmedEmail, password });
      } catch (primaryErr: any) {
        if (devModeActive && primaryErr?.status === 401) {
          await devLogin({ email: trimmedEmail, password });
        } else {
          throw primaryErr;
        }
      }
      navigate(from, { replace: true });
    } catch (err: any) {
      setFormError(err?.message || 'Invalid email or password. Please try again.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="min-h-[80vh] flex flex-col justify-center py-12 sm:px-6 lg:px-8">
      <div className="sm:mx-auto sm:w-full sm:max-w-md">
        <div className="flex justify-center">
          <div className="w-12 h-12 rounded-2xl bg-gradient-to-tr from-emerald-600 to-green-500 flex items-center justify-center text-white shadow-lg shadow-emerald-500/25">
            <Leaf className="w-6 h-6" />
          </div>
        </div>
        <h2 className="mt-4 text-center text-3xl font-extrabold text-slate-900 tracking-tight">
          Sign in to EcoPlan
        </h2>
        <p className="mt-2 text-center text-sm text-slate-600">
          Sustainable Event Planning & Institutional Governance
        </p>
      </div>

      <div className="mt-8 sm:mx-auto sm:w-full sm:max-w-md">
        <div className="bg-white py-8 px-6 shadow-sm border border-slate-200 sm:rounded-2xl sm:px-10">
          {(formError || authError) && (
            <div className="mb-6 rounded-xl bg-red-50 border border-red-200 p-4 flex items-start space-x-3 text-red-800">
              <AlertCircle className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
              <div className="text-sm font-medium">
                {formError || authError}
              </div>
            </div>
          )}

          <form className="space-y-5" onSubmit={handleSubmit} noValidate>
            <div>
              <label
                htmlFor="email"
                className="block text-sm font-semibold text-slate-700"
              >
                Email Address
              </label>
              <div className="mt-1 relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Mail className="w-5 h-5" />
                </div>
                <input
                  id="email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="Enter your email address"
                  className="block w-full pl-10 pr-3 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm"
                />
              </div>
            </div>

            <div>
              <label
                htmlFor="password"
                className="block text-sm font-semibold text-slate-700"
              >
                Password
              </label>
              <div className="mt-1 relative rounded-xl shadow-sm">
                <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                  <Lock className="w-5 h-5" />
                </div>
                <input
                  id="password"
                  name="password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="block w-full pl-10 pr-10 py-2.5 border border-slate-300 rounded-xl leading-5 bg-white placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-emerald-500 text-sm"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute inset-y-0 right-0 pr-3 flex items-center text-slate-400 hover:text-slate-600"
                >
                  {showPassword ? (
                    <EyeOff className="w-4 h-4" />
                  ) : (
                    <Eye className="w-4 h-4" />
                  )}
                </button>
              </div>
            </div>

            <div>
              <button
                type="submit"
                disabled={isSubmitting}
                className="w-full flex justify-center items-center py-2.5 px-4 border border-transparent rounded-xl shadow-sm text-sm font-semibold text-white bg-emerald-600 hover:bg-emerald-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-emerald-500 disabled:opacity-50 transition-colors"
              >
                {isSubmitting ? (
                  <>
                    <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    <span>Signing in...</span>
                  </>
                ) : (
                  <>
                    <span>Sign in</span>
                    <ArrowRight className="w-4 h-4 ml-2" />
                  </>
                )}
              </button>
            </div>
          </form>

          <div className="mt-6 pt-6 border-t border-slate-200">
            <div className="flex items-start space-x-2.5 text-xs text-slate-500 bg-slate-50 p-3.5 rounded-xl border border-slate-100">
              <ShieldCheck className="w-4 h-4 text-emerald-600 flex-shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold text-slate-700 mb-0.5">
                  Institutional Access Only
                </p>
                <p>
                  Accounts and memberships are provisioned through college administrator invitations. If you received an invitation link, please use that link to register and activate your account.
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
