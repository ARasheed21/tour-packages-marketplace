import { setupServer } from "msw/node";

import { emptyMarketplace, noBookings, signedOut } from "./handlers";

/** A pretend API. Each test starts signed out and adds the answers it needs. */
export const server = setupServer(...signedOut, ...emptyMarketplace, ...noBookings);
