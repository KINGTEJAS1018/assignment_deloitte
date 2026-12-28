import { NavLink } from 'react-router-dom';
import { BrandMark } from '../atoms';
import styles from './SidebarRail.module.scss';

interface NavEntry {
  to: string;
  label: string;
  icon: string;
}

const NAV_GROUPS: NavEntry[][] = [
  [
    { to: '/chat', label: 'Chat', icon: '💬' },
    { to: '/tasks', label: 'Tasks', icon: '☑' },
    { to: '/notes', label: 'Notes', icon: '📝' },
    { to: '/calendar', label: 'Calendar', icon: '📅' },
    { to: '/files', label: 'Files', icon: '📁' },
    { to: '/documents', label: 'Documents', icon: '📄' },
  ],
  [
    { to: '/jobs', label: 'Jobs', icon: '⚙' },
    { to: '/runs', label: 'Runs', icon: '⏱' },
    { to: '/workflows', label: 'Workflows', icon: '🔀' },
    { to: '/assistants', label: 'Assistants', icon: '✨' },
  ],
  [
    { to: '/approvals', label: 'Approvals', icon: '🛡' },
    { to: '/rules', label: 'Rules', icon: '📜' },
    { to: '/audit', label: 'Audit', icon: '🔎' },
    { to: '/memory', label: 'Memory', icon: '🧠' },
  ],
  [
    { to: '/usage', label: 'Usage & cost', icon: '📊' },
    { to: '/models', label: 'Models', icon: '🤖' },
    { to: '/settings', label: 'Settings', icon: '🔧' },
  ],
];

export function SidebarRail({ badges = {} }: { badges?: Record<string, number> }) {
  return (
    <aside className={styles.rail} aria-label="Primary navigation">
      <div className={styles.brand}>
        <BrandMark size="sm" />
        <span className={styles.brandText}>Lumi</span>
      </div>

      <nav>
        {NAV_GROUPS.map((group, gi) => (
          <div className={styles.group} key={gi}>
            {group.map((item) => {
              const count = badges[item.to] ?? 0;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) => `${styles.item} ${isActive ? styles.active : ''}`}
                >
                  <span className={styles.icon} aria-hidden="true">
                    {item.icon}
                  </span>
                  <span className={styles.label}>{item.label}</span>
                  {count > 0 && (
                    <span className={styles.countBadge} aria-label={`${count} pending`}>
                      {count}
                    </span>
                  )}
                </NavLink>
              );
            })}
          </div>
        ))}
      </nav>

      <div className={styles.footer}>
        <div className={styles.profile}>Local profile</div>
        <div>Session token active</div>
      </div>
    </aside>
  );
}
