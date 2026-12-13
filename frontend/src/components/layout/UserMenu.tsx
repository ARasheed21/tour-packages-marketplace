import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { ChevronDown, LogOut } from "lucide-react";
import { Link, useNavigate } from "react-router";

import { logout } from "@/auth/api";
import type { User } from "@/auth/session";

import { initials } from "@/lib/initials";

import { accountMenu } from "./nav";

const ROLE_LABEL: Record<User["role"], string> = {
  traveler: "Traveler",
  provider: "Provider",
  admin: "Admin",
};

export function UserMenu({ user }: { user: User }) {
  const navigate = useNavigate();
  const onLogout = async () => {
    // Leave first: a protected page would otherwise send the signed-out person to log in, and
    // remember itself for whoever logs in next.
    await navigate("/", { replace: true });
    await logout().catch(() => undefined);
  };

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className="flex items-center gap-2 rounded-full py-1 pr-2 pl-1 text-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 data-[state=open]:bg-primary-soft">
        <span className="sr-only">Account menu for {user.name}</span>
        <span
          aria-hidden
          className="grid size-9 place-items-center rounded-full border-2 border-primary bg-surface text-xs font-semibold"
        >
          {initials(user.name)}
        </span>
        <ChevronDown className="size-4" aria-hidden />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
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
            onSelect={() => void onLogout()}
            className="flex cursor-pointer items-center gap-2.5 rounded-control px-3 py-2.5 text-sm font-medium text-[#c62828] outline-none data-highlighted:bg-[#fff0f0]"
          >
            <LogOut className="size-4" aria-hidden />
            Log out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
