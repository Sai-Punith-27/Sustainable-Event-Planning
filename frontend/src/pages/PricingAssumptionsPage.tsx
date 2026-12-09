import React, { useState, useEffect } from 'react';
import {
  Tag,
  Sliders,
  Search,
  CheckCircle2,
  AlertCircle,
  Building2,
  MapPin,
  X,
  DollarSign,
  Clock,
  ShieldCheck,
} from 'lucide-react';
import { pricingApi } from '../api/pricing';
import { assumptionsApi, AssumptionItem } from '../api/assumptions';
import { ReferencePrice, PriceSourceType, PriceVerificationStatus } from '../types/pricing';

const COST_CATEGORIES = [
  { value: '', label: 'All Categories' },
  { value: 'VENUE_AUDITORIUM', label: 'Venue & Auditorium' },
  { value: 'FOOD_CATERING', label: 'Food & Catering' },
  { value: 'PACKAGING_HYDRATION', label: 'Packaging & Hydration' },
  { value: 'EQUIPMENT_AV', label: 'Equipment & AV' },
  { value: 'DECORATIONS_STAGE', label: 'Decorations & Stage' },
  { value: 'FURNITURE', label: 'Furniture & Seating' },
  { value: 'PRINTING_STATIONERY', label: 'Printing & Stationery' },
  { value: 'CERTIFICATES_GIFTS', label: 'Certificates & Gifts' },
  { value: 'TRANSPORTATION_LOGISTICS', label: 'Transport & Logistics' },
  { value: 'ELECTRICITY_GENERATOR', label: 'Electricity & Generator' },
  { value: 'CLEANING_HOUSEKEEPING', label: 'Cleaning & Housekeeping' },
  { value: 'SECURITY_MEDICAL', label: 'Security & Medical' },
  { value: 'STAFF_VOLUNTEERS', label: 'Staff & Volunteers' },
  { value: 'OTHER', label: 'Other' },
];

export const PricingAssumptionsPage: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'PRICING' | 'ASSUMPTIONS'>('PRICING');

  // Pricing State
  const [prices, setPrices] = useState<ReferencePrice[]>([]);
  const [loadingPrices, setLoadingPrices] = useState(false);
  const [selectedCategory, setSelectedCategory] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  // Assumptions State
  const [assumptions, setAssumptions] = useState<AssumptionItem[]>([]);
  const [loadingAssumptions, setLoadingAssumptions] = useState(false);
  const [assumptionCategory, setAssumptionCategory] = useState('');

  const [notification, setNotification] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  const showNotification = (message: string, type: 'success' | 'error' = 'success') => {
    setNotification({ type, message });
    setTimeout(() => setNotification(null), 4000);
  };

  const loadPrices = async () => {
    setLoadingPrices(true);
    try {
      const data = await pricingApi.list({
        category: selectedCategory || undefined,
        verification_status: statusFilter || undefined,
      });
      setPrices(data || []);
    } catch (err: any) {
      showNotification(`Failed to load prices: ${err.message}`, 'error');
    } finally {
      setLoadingPrices(false);
    }
  };

  const loadAssumptions = async () => {
    setLoadingAssumptions(true);
    try {
      const data = await assumptionsApi.list(assumptionCategory || undefined);
      setAssumptions(data || []);
    } catch (err: any) {
      showNotification(`Failed to load assumptions: ${err.message}`, 'error');
    } finally {
      setLoadingAssumptions(false);
    }
  };

  useEffect(() => {
    if (activeTab === 'PRICING') {
      loadPrices();
    } else {
      loadAssumptions();
    }
  }, [activeTab, selectedCategory, statusFilter, assumptionCategory]);

  const filteredPrices = prices.filter((p) => {
    if (!searchQuery) return true;
    const q = searchQuery.toLowerCase();
    return (
      p.name.toLowerCase().includes(q) ||
      (p.vendor && p.vendor.toLowerCase().includes(q)) ||
      (p.location && p.location.toLowerCase().includes(q))
    );
  });

  const getSourceBadge = (source: PriceSourceType | string, verificationStatus?: PriceVerificationStatus | string) => {
    switch (source) {
      case 'ACTUAL':
      case 'HISTORICAL_ACTUAL':
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300">
            Actual Invoice
          </span>
        );
      case 'CONFIRMED_QUOTATION':
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-blue-100 text-blue-800 border border-blue-300">
            Confirmed Quotation
          </span>
        );
      case 'USER_PROVIDED':
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-sky-100 text-sky-800 border border-sky-300">
            Organizer-Provided Price
          </span>
        );
      case 'ML_PREDICTED':
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-indigo-100 text-indigo-800 border border-indigo-300">
            ML Predicted
          </span>
        );
      case 'ESTIMATED':
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800 border border-amber-300">
            Estimated Price
          </span>
        );
      case 'REFERENCE':
      default:
        if (verificationStatus === 'PROVISIONAL') {
          return (
            <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-900 border border-amber-300">
              Provisional Reference Price
            </span>
          );
        }
        if (verificationStatus === 'UNVERIFIED') {
          return (
            <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-300">
              Unverified Reference Price
            </span>
          );
        }
        return (
          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-purple-100 text-purple-800 border border-purple-300">
            Verified Reference Price
          </span>
        );
    }
  };

  const getStatusBadge = (status: PriceVerificationStatus | string) => {
    switch (status) {
      case 'VERIFIED':
        return (
          <span className="inline-flex items-center text-xs font-medium text-emerald-700 bg-emerald-50 px-2 py-0.5 rounded border border-emerald-200">
            <CheckCircle2 className="w-3 h-3 mr-1" /> Verified (Evidence on File)
          </span>
        );
      case 'PROVISIONAL':
        return (
          <span className="inline-flex items-center text-xs font-medium text-amber-700 bg-amber-50 px-2 py-0.5 rounded border border-amber-200">
            <Clock className="w-3 h-3 mr-1" /> Provisional (Requires Confirmation)
          </span>
        );
      case 'EXPIRED':
        return (
          <span className="inline-flex items-center text-xs font-medium text-rose-700 bg-rose-50 px-2 py-0.5 rounded border border-rose-200">
            <AlertCircle className="w-3 h-3 mr-1" /> Expired (Not Usable)
          </span>
        );
      case 'UNVERIFIED':
      default:
        return (
          <span className="inline-flex items-center text-xs font-medium text-slate-700 bg-slate-100 px-2 py-0.5 rounded border border-slate-200">
            Unverified (No Documentation)
          </span>
        );
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      {/* Header Banner */}
      <div className="bg-white border border-slate-200 rounded-2xl p-6 shadow-sm flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center space-x-2">
            <span className="p-2 bg-emerald-50 text-emerald-700 rounded-lg">
              <Tag className="w-5 h-5" />
            </span>
            <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">
              Pricing & Assumptions Directory
            </h1>
          </div>
          <p className="mt-1 text-sm text-slate-500">
            Centralized benchmarks, verified vendor rates, and institutional planning heuristics.
          </p>
        </div>

        {/* Tab Controls */}
        <div className="flex items-center bg-slate-100 p-1 rounded-xl self-start md:self-auto border border-slate-200">
          <button
            onClick={() => setActiveTab('PRICING')}
            className={`flex items-center space-x-2 px-4 py-2 rounded-lg text-sm font-semibold transition-all ${activeTab === 'PRICING'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
              }`}
          >
            <DollarSign className="w-4 h-4 text-emerald-600" />
            <span>Pricing Catalog ({prices.length})</span>
          </button>
          <button
            onClick={() => setActiveTab('ASSUMPTIONS')}
            className={`flex items-center space-x-2 px-4 py-2 rounded-lg text-sm font-semibold transition-all ${activeTab === 'ASSUMPTIONS'
                ? 'bg-white text-slate-900 shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
              }`}
          >
            <Sliders className="w-4 h-4 text-emerald-600" />
            <span>Assumptions ({assumptions.length})</span>
          </button>
        </div>
      </div>

      {/* Notification Banner */}
      {notification && (
        <div
          role="alert"
          className={`p-4 rounded-xl border flex items-center justify-between ${notification.type === 'success'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-rose-50 border-rose-200 text-rose-800'
            }`}
        >
          <div className="flex items-center space-x-2 text-sm font-medium">
            {notification.type === 'success' ? (
              <CheckCircle2 className="w-5 h-5 text-emerald-600" />
            ) : (
              <AlertCircle className="w-5 h-5 text-rose-600" />
            )}
            <span>{notification.message}</span>
          </div>
          <button onClick={() => setNotification(null)} className="text-slate-400 hover:text-slate-600">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* TAB 1: PRICING CATALOG */}
      {activeTab === 'PRICING' && (
        <div className="space-y-4">
          {/* Controls Bar */}
          <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm flex flex-col md:flex-row items-center justify-between gap-4">
            <div className="flex flex-wrap items-center gap-3 w-full md:w-auto">
              {/* Search */}
              <div className="relative flex-1 sm:w-64">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="text"
                  placeholder="Search item, vendor, location..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full pl-9 pr-4 py-2 text-sm border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent"
                />
              </div>

              {/* Category Filter */}
              <select
                value={selectedCategory}
                onChange={(e) => setSelectedCategory(e.target.value)}
                className="text-sm border border-slate-200 rounded-lg px-3 py-2 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                {COST_CATEGORIES.map((c) => (
                  <option key={c.value} value={c.value}>
                    {c.label}
                  </option>
                ))}
              </select>

              {/* Status Filter */}
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="text-sm border border-slate-200 rounded-lg px-3 py-2 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="">All Statuses</option>
                <option value="VERIFIED">Verified</option>
                <option value="PROVISIONAL">Provisional</option>
                <option value="UNVERIFIED">Unverified</option>
                <option value="EXPIRED">Expired</option>
              </select>
            </div>

            {/* Read-only global catalog notice */}
            <div className="flex items-center space-x-3 w-full md:w-auto justify-end">
              <div
                data-testid="pricing-readonly-badge"
                className="inline-flex items-center space-x-2 px-3 py-1.5 rounded-lg bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-700"
              >
                <ShieldCheck className="w-4 h-4 text-slate-500 shrink-0" />
                <span>Shared platform reference pricing is read-only. Event-specific overrides can be managed separately.</span>
              </div>
            </div>
          </div>

          {/* Pricing Grid */}
          {loadingPrices ? (
            <div className="text-center py-12 text-sm text-slate-500">Loading catalog benchmarks...</div>
          ) : filteredPrices.length === 0 ? (
            <div className="bg-white border border-slate-200 rounded-xl p-12 text-center">
              <Tag className="w-8 h-8 text-slate-400 mx-auto mb-2" />
              <h3 className="text-base font-bold text-slate-800">No Pricing Records Found</h3>
              <p className="text-sm text-slate-500 mt-1 max-w-md mx-auto">
                No prices match the active filters.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
              {filteredPrices.map((price) => (
                <div
                  key={price.id}
                  className="bg-white border border-slate-200 rounded-xl p-5 shadow-sm hover:shadow-md transition-shadow flex flex-col justify-between"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                          {price.category.replace(/_/g, ' ')}
                        </span>
                        <h4 className="text-base font-bold text-slate-900 leading-snug">{price.name}</h4>
                      </div>
                      <div className="flex flex-col items-end gap-1">
                        {getStatusBadge(price.verification_status)}
                        {getSourceBadge(price.source_type, price.verification_status)}
                      </div>
                    </div>

                    <div className="bg-slate-50 border border-slate-100 rounded-lg p-3 flex items-baseline justify-between">
                      <span className="text-xs text-slate-500 font-medium">Benchmark Rate:</span>
                      <div className="text-right">
                        <span className="text-lg font-extrabold text-slate-900">
                          ₹{Number(price.unit_price).toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                        </span>
                        <span className="text-xs text-slate-500 ml-1">/ {price.pricing_unit.replace('PER_', '').toLowerCase()}</span>
                      </div>
                    </div>

                    <div className="text-xs space-y-1 text-slate-500">
                      {price.location && (
                        <div className="flex items-center space-x-1.5">
                          <MapPin className="w-3.5 h-3.5 text-slate-400" />
                          <span>{price.location}</span>
                        </div>
                      )}
                      {price.vendor && (
                        <div className="flex items-center space-x-1.5">
                          <Building2 className="w-3.5 h-3.5 text-slate-400" />
                          <span>Vendor: {price.vendor}</span>
                        </div>
                      )}
                      {price.notes && (
                        <p className="text-slate-600 italic text-[11px] mt-1 pt-1 border-t border-slate-100">
                          "{price.notes}"
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="mt-4 pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-400">
                    <span>Valid from {price.valid_from}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: ASSUMPTIONS DIRECTORY */}
      {activeTab === 'ASSUMPTIONS' && (
        <div className="space-y-4">
          <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-sm flex flex-col md:flex-row items-center justify-between gap-4">
            <div className="flex items-center space-x-3 w-full md:w-auto">
              <select
                value={assumptionCategory}
                onChange={(e) => setAssumptionCategory(e.target.value)}
                className="text-sm border border-slate-200 rounded-lg px-3 py-2 bg-white focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                <option value="">All Categories</option>
                <option value="FOOD">Food & Catering</option>
                <option value="WASTE">Waste & Packaging</option>
                <option value="SCHEDULING">Scheduling & Operations</option>
                <option value="GENERAL">General</option>
              </select>
            </div>

            <div
              data-testid="assumptions-readonly-badge"
              className="inline-flex items-center space-x-2 px-3 py-1.5 rounded-lg bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-700"
            >
              <ShieldCheck className="w-4 h-4 text-slate-500" />
              <span>Global defaults are read-only; overrides are scoped per event</span>
            </div>
          </div>

          {loadingAssumptions ? (
            <div className="text-center py-12 text-sm text-slate-500">Loading assumptions...</div>
          ) : assumptions.length === 0 ? (
            <div className="bg-white border border-slate-200 rounded-xl p-12 text-center text-sm text-slate-500">
              No assumptions found in database.
            </div>
          ) : (
            <div className="bg-white border border-slate-200 rounded-xl overflow-hidden shadow-sm">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm text-slate-600">
                  <thead className="bg-slate-50 text-xs uppercase font-semibold text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-6 py-3">Category</th>
                      <th className="px-6 py-3">Parameter Key</th>
                      <th className="px-6 py-3">Resolved Value</th>
                      <th className="px-6 py-3">Source & Scope</th>
                      <th className="px-6 py-3">Confidence</th>
                      <th className="px-6 py-3">Reference Basis</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 font-mono text-xs">
                    {assumptions.map((item) => (
                      <tr key={item.id} className="hover:bg-slate-50 transition-colors">
                        <td className="px-6 py-4 font-sans font-semibold text-slate-900">{item.category}</td>
                        <td className="px-6 py-4 text-emerald-700 font-bold">{item.parameter}</td>
                        <td className="px-6 py-4 font-sans font-bold text-slate-900">
                          {item.value} <span className="font-normal text-slate-500 text-xs">{item.unit}</span>
                        </td>
                        <td className="px-6 py-4 font-sans">
                          <span className="px-2 py-0.5 rounded-full text-[11px] font-semibold bg-slate-100 text-slate-700">
                            {item.source_type} ({item.event_id ? `Event #${item.event_id}` : 'Global'})
                          </span>
                        </td>
                        <td className="px-6 py-4 font-sans">
                          {item.confidence ? `${Math.round(Number(item.confidence) * 100)}%` : '—'}
                        </td>
                        <td className="px-6 py-4 font-sans text-slate-500 text-xs max-w-xs truncate" title={item.reference_notes || item.description || ''}>
                          {item.reference_notes || item.description || 'Institutional benchmark'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

    </div>
  );
};
