import type { ReactNode } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  useGetSafetyModeQuery,
  useGetUsageSummaryQuery,
  useListApprovalsQuery,
  useListJobsQuery,
} from '../../api/lumiApi';
import { useAppDispatch, useAppSelector } from '../../store';
import { setBanners } from '../../store/connectionSlice';
import { BannerSlot, SidebarRail, TopBar, type ActiveBanner } from '../organisms';
import styles from './AppShellTemplate.module.scss';

const TITLES: Record<string, string> = {
  '/chat': 'Chat',
  '/tasks': 'Tasks',
  '/notes': 'Notes',
  '/calendar': 'Calendar',
  '/files': 'Files',
  '/documents': 'Documents',
  '/jobs': 'Jobs',
  '/runs': 'Runs',
  '/workflows': 'Workflows',
  '/assistants': 'Assistants',
  '/approvals': 'Approvals',
  '/rules': 'Rules',
  '/audit': 'Audit',
  '/memory': 'Memory',
  '/usage': 'Usage & cost',
  '/models': 'Models',
  '/settings': 'Settings',
};

export function AppShellTemplate({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const conn = useAppSelector((s) => s.connection);
  const { data: usage } = useGetUsageSummaryQuery(undefined, { skip: !conn.token });
  const { data: safetyMode } = useGetSafetyModeQuery(undefined, { skip: !conn.token });
  const { data: jobs = [] } = useListJobsQuery(undefined, { skip: !conn.token });
  const { data: pendingApprovals = [] } = useListApprovalsQuery('pending', { skip: !conn.token });

  const activeJobCount = jobs.filter((j) => j.status === 'running' || j.status === 'pending' || j.status === 'waiting').length;
  const navBadges: Record<string, number> = {
    '/jobs': activeJobCount,
    '/approvals': pendingApprovals.length,
  };

  const dryRunOn = conn.dryRunActive || safetyMode?.dry_run === true;

  const banner: ActiveBanner | null = (() => {
    if (conn.status === 'unreachable') {
      return {
        tone: 'err',
        message: 'Backend not reachable. Retrying when you reconnect.',
        actionLabel: 'Reconnect',
        onAction: () => navigate('/connect'),
      };
    }
    if (conn.status === 'wrong_token') {
      return {
        tone: 'warn',
        message: 'Token rejected. It may have changed in your backend.',
        actionLabel: 'Update token',
        onAction: () => navigate('/connect'),
      };
    }
    if (conn.llmKeyMissing) {
      return {
        tone: 'warn',
        message: 'LLM key missing. Add your key to your backend environment file.',
        actionLabel: 'How to fix',
        onAction: () => navigate('/settings'),
      };
    }
    if (dryRunOn) {
      return {
        tone: 'dryrun',
        message: 'Dry run is on. Nothing will be changed — actions show "Would do".',
        actionLabel: 'View rules',
        onAction: () => navigate('/rules'),
      };
    }
    if (conn.staleBanner) {
      return {
        tone: 'info',
        message: 'This screen is out of date. Another change arrived.',
        actionLabel: 'Refresh',
        onAction: () => dispatch(setBanners({ staleBanner: false })),
      };
    }
    return null;
  })();

  return (
    <div className={styles.shell}>
      <SidebarRail badges={navBadges} />
      <div className={styles.main}>
        <TopBar
          title={TITLES[location.pathname] ?? 'Lumi'}
          dryRunOn={dryRunOn}
          status={conn.status}
          baseUrl={conn.baseUrl}
          todayCostUsd={usage?.total_cost_usd ?? 0}
          onSearchClick={() => navigate('/notes')}
          onStatusClick={() => navigate('/connect')}
        />
        <BannerSlot banner={banner} />
        <main className={styles.content}>{children}</main>
      </div>
    </div>
  );
}
