import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ChevronDown, LogOut } from "lucide-react";
import { Link } from "react-router";

import type { User } from "@/auth/session";
import { useLogout } from "@/auth/use-logout";

import { initials } from "@/lib/initials";

import { accountMenu } from "./nav";

const ROLE_LABEL: Record<User["role"], string> = {
  traveler: "Traveler",
  provider: "Provider",
  admin: "Admin",
};

export function UserMenu({ user }: { user: User }) {
  const onLogout = useLogout();

  return (
    // Not modal, and inside the header: the rest of the page stays there for screen readers.
    <DropdownMenu.Root modal={false}>
      <DropdownMenu.Trigger className="flex items-center gap-2 rounded-full py-1 pr-2 pl-1 text-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 data-[state=open]:bg-primary-soft over-hero:text-white over-hero:hover:bg-white/15 over-hero:focus-visible:outline-white over-hero:data-[state=open]:bg-white/15">
        <span className="sr-only">Account menu for {user.name}</span>
        <span
          aria-hidden
          className="grid size-9 place-items-center rounded-full border-2 border-primary bg-surface text-xs font-semibold text-primary"
        >
          {initials(user.name)}
        </span>
        <ChevronDown className="size-4" aria-hidden />
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        align="end"
        sideOffset={8}
        className="z-50 w-64 rounded-[14px] bg-surface p-1.5 shadow-menu"
      >
        <div className="px-3 py-2.5">
          <p className="truncate text-sm font-semibold text-foreground">{user.name}</p>
          <p className="truncate text-xs text-muted-foreground">{user.email}</p>
          <p className="mt-1.5 inline-flex rounded-full bg-primary-soft px-2 py-0.5 text-caption font-medium text-primary">
            {ROLE_LABEL[user.role]}
          </p>
        </div>
        <DropdownMenu.Separator className="my-1 h-px bg-border" />
        {accountMenu(user.role).map(({ to, label, Icon }) => (
          <DropdownMenu.Item key={to} asChild>
            <Link
              to={to}
              className="flex items-center gap-2.5 rounded-control px-3 py-2.5 text-sm font-medium text-foreground outline-none data-highlighted:bg-primary-soft data-highlighted:text-primary"
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </Link>
          </DropdownMenu.Item>
        ))}
        <DropdownMenu.Separator className="my-1 h-px bg-border" />
        <DropdownMenu.Item
          onSelect={onLogout}
          className="flex cursor-pointer items-center gap-2.5 rounded-control px-3 py-2.5 text-sm font-medium text-danger-hover outline-none data-highlighted:bg-danger-soft"
        >
          <LogOut className="size-4" aria-hidden />
          Log out
        </DropdownMenu.Item>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}
