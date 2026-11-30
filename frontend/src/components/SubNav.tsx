import { NavLink } from "react-router";
import "./SubNav.css";

/** Panel alt menüsü (sistem paneli, kulüp paneli). Dar ekranda yatay kayar. */
export default function SubNav({
  label,
  links,
}: {
  label: string;
  links: { to: string; label: string; end?: boolean }[];
}) {
  return (
    <nav className="subnav" aria-label={label}>
      {links.map((l) => (
        <NavLink key={l.to} to={l.to} end={l.end} className="subnav__link">
          {l.label}
        </NavLink>
      ))}
    </nav>
  );
}
