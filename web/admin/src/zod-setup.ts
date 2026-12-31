import { z } from "zod";

// zod would otherwise try to make code at run time, which the page security policy (nginx.conf) forbids.
// This must run before any form check is made, so main.tsx imports this file first.
z.config({ jitless: true });
