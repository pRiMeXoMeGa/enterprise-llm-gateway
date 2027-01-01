import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, call, callVersioned, type Schemas } from "@/api/client";
import {
  type Me,
  type Organization,
  type OrganizationRecord,
  refreshOrg,
  useMethods,
  useRegion,
} from "@/api/queries";
import { useConfirmed } from "@/components/confirm";
import { DataTable } from "@/components/data-table";
import { Badge, PageHeader, Row, Section, Switch } from "@/components/page";
import { Failed, FormMessage, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { Input, NativeSelect } from "@/components/ui/input";
import { ChangedMeanwhile, useVersionedForm } from "@/components/versioned";
import { LANGUAGES } from "@/i18n";
import { useDates } from "@/lib/dates";

const FIELDS = ["name", "default_language", "allow_email_sign_in", "require_second_factor"] as const;
type Shown = (typeof FIELDS)[number];

export function SettingsPage({ me, org }: { me: NonNullable<Me>; org: Organization }) {
  const { t } = useTranslation();
  const region = useRegion();
  const canEdit = org.permissions.includes("organization.manage");
  const canSignIn = org.permissions.includes("sign_in.manage");
  const [confirmed, confirmDialog] = useConfirmed();
  const path = { organization_id: org.id };
  const form = useVersionedForm<OrganizationRecord>({
    queryKey: ["org", org.id, "record"],
    read: () => callVersioned(api.GET("/organizations/{organization_id}", { params: { path } })),
    save: (changes, etag) =>
      confirmed(() =>
        callVersioned(
          api.PATCH("/organizations/{organization_id}", {
            params: { path, header: { "If-Match": etag } },
            body: Object.fromEntries(FIELDS.filter((f) => f in changes).map((f) => [f, changes[f]])),
          }),
        ),
      ).then(async (saved) => {
        await refreshOrg(org.id);
        return saved;
      }),
  });
  if (form.query.isPending) return <Loading />;
  if (form.query.isError || !form.values)
    return <Failed error={form.query.error} onRetry={() => void form.query.refetch()} />;
  const v = form.values;
  const label = (field: Shown) => t(`settings.fields.${field}`);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (v.name.trim()) form.save();
  };
  return (
    <div className="grid gap-6">
      <PageHeader
        title={t("settings.title")}
        actions={
          canEdit && (
            <Button
              type="submit"
              form="organization-settings"
              variant="main"
              disabled={form.saving || !form.dirty}
            >
              {t("common.saveChanges")}
            </Button>
          )
        }
      />
      <form id="organization-settings" onSubmit={submit} noValidate>
        {form.newest && form.read && (
          <ChangedMeanwhile
            read={form.read}
            newest={form.newest}
            fields={[...FIELDS]}
            label={label}
            show={(field, value) =>
              field === "default_language"
                ? t(`account.languages.${value as "en"}`)
                : typeof value === "boolean"
                  ? value
                    ? t("common.on")
                    : t("common.off")
                  : String(value)
            }
            onRetry={form.retry}
            onKeep={form.keepTheirs}
          />
        )}
        <fieldset disabled={!canEdit} className="contents">
          <Section title={t("settings.organization")} text={t("settings.organizationText")}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={label("name")} error={v.name.trim() ? undefined : t("common.required")}>
                {(control) => (
                  <Input
                    {...control}
                    maxLength={200}
                    value={v.name}
                    onChange={(e) => form.change({ name: e.target.value })}
                  />
                )}
              </Field>
              <Field label={label("default_language")}>
                {(control) => (
                  <NativeSelect
                    {...control}
                    value={v.default_language}
                    onChange={(e) => form.change({ default_language: e.target.value })}
                  >
                    {LANGUAGES.map((l) => (
                      <option key={l} value={l}>
                        {t(`account.languages.${l}`)}
                      </option>
                    ))}
                  </NativeSelect>
                )}
              </Field>
            </div>
          </Section>
          <Section title={t("settings.region")} text={t("settings.regionText")}>
            <p className="rounded-md bg-muted p-3 text-sm">
              {region && <span className="font-semibold">{t(`regions.${region}` as "regions.uae")}. </span>}
              {t("settings.regionFixed")}
            </p>
          </Section>
          <Section title={t("settings.ways")} text={t("settings.waysText")}>
            <Switch
              label={label("allow_email_sign_in")}
              detail={t("settings.emailText")}
              checked={v.allow_email_sign_in}
              onChange={(allow_email_sign_in) => form.change({ allow_email_sign_in })}
            />
            <Switch
              label={label("require_second_factor")}
              detail={t("settings.secondStepText")}
              checked={v.require_second_factor}
              onChange={(require_second_factor) => form.change({ require_second_factor })}
            />
          </Section>
        </fieldset>
        <div className="grid gap-2">
          {form.saved && (
            <p role="status" className="text-sm text-muted-foreground">
              {t("common.saved")}
            </p>
          )}
          <FormMessage error={form.error} />
        </div>
      </form>
      <CompanySignIn org={org} canEdit={canSignIn} />
      {org.permissions.includes("settings.read") && <Published org={org} />}
      {me.platform_owner && <EmergencyAccounts />}
      <Section title={t("settings.kept")} text={t("settings.keptText")}>
        <div className="grid gap-3">
          <Row title={t("settings.usageRecords")}>
            <span className="text-sm">{t("settings.months", { count: v.usage_retention_months })}</span>
          </Row>
          <Row title={t("settings.auditLog")}>
            <span className="text-sm">{t("settings.neverDeleted")}</span>
          </Row>
          <Row title={t("settings.prompts")}>
            <span className="text-sm">{t("settings.promptsKept")}</span>
          </Row>
        </div>
      </Section>
      {confirmDialog}
    </div>
  );
}

type Domain = Schemas["Domain"];
type Tenant = Schemas["MicrosoftTenant"];
type RoleLink = Schemas["MicrosoftRoleInput"];
const LINKED_ROLES: RoleLink["role_code"][] = [
  "organization_admin",
  "security_admin",
  "finance_admin",
  "analyst",
  "auditor",
];

const asLink = (l: { tenant_id: string; entra_role: string; role_code: string }): RoleLink => ({
  tenant_id: l.tenant_id,
  entra_role: l.entra_role,
  role_code: l.role_code as RoleLink["role_code"],
});
/** One Microsoft role in one tenant gives one role here. */
const sameLink = (a: RoleLink, b: RoleLink) =>
  a.tenant_id === b.tenant_id && a.entra_role === b.entra_role.trim();

/** Company domains, Microsoft tenants and the links between Microsoft roles and ours, from step 1.08. */
function CompanySignIn({ org, canEdit }: { org: Organization; canEdit: boolean }) {
  const { t } = useTranslation();
  const { day } = useDates();
  const microsoft = useMethods().data?.microsoft;
  const [confirmed, confirmDialog] = useConfirmed();
  const path = { organization_id: org.id };
  const [domain, setDomain] = useState("");
  const [link, setLink] = useState<RoleLink>({ tenant_id: "", entra_role: "", role_code: "analyst" });
  const domains = useQuery({
    queryKey: ["org", org.id, "domains"],
    queryFn: () =>
      call(api.GET("/organizations/{organization_id}/domains", { params: { path, query: { limit: 200 } } })),
  });
  const tenants = useQuery({
    queryKey: ["org", org.id, "tenants"],
    queryFn: () =>
      call(
        api.GET("/organizations/{organization_id}/microsoft-tenants", {
          params: { path, query: { limit: 200 } },
        }),
      ),
  });
  const readLinks = () =>
    call(
      api.GET("/organizations/{organization_id}/microsoft-roles", {
        params: { path, query: { limit: 200 } },
      }),
    );
  const links = useQuery({ queryKey: ["org", org.id, "role-links"], queryFn: readLinks });
  const done = (part: string) => () => refreshOrg(org.id, part);
  const addDomain = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(
          api.POST("/organizations/{organization_id}/domains", {
            params: { path },
            body: { domain: domain.trim() },
          }),
        ),
      ),
    onSuccess: () => {
      setDomain("");
      return refreshOrg(org.id, "domains");
    },
  });
  const verify = useMutation({
    mutationFn: (d: Domain) =>
      call(
        api.POST("/organizations/{organization_id}/domains/{domain}/verify", {
          params: { path: { ...path, domain: d.domain } },
        }),
      ),
    onSuccess: done("domains"),
  });
  const removeDomain = useMutation({
    mutationFn: (d: Domain) =>
      confirmed(() =>
        call(
          api.DELETE("/organizations/{organization_id}/domains/{domain}", {
            params: { path: { ...path, domain: d.domain } },
          }),
        ),
      ),
    onSuccess: done("domains"),
  });
  const approveTenant = useMutation({
    mutationFn: () =>
      confirmed(() =>
        call(api.POST("/organizations/{organization_id}/microsoft-tenants", { params: { path }, body: {} })),
      ),
    onSuccess: (answer) => window.location.assign(answer.address),
  });
  const removeTenant = useMutation({
    mutationFn: (tenant: Tenant) =>
      confirmed(() =>
        call(
          api.DELETE("/organizations/{organization_id}/microsoft-tenants/{microsoft_tenant_id}", {
            params: { path: { ...path, microsoft_tenant_id: tenant.tenant_id } },
          }),
        ),
      ),
    onSuccess: done("tenants"),
  });
  // The whole list is sent: it is read again just before, so a link someone else made meanwhile stays.
  const replaceLinks = useMutation({
    mutationFn: (change: (links: RoleLink[]) => RoleLink[]) =>
      confirmed(async () => {
        const now = (await readLinks()).items.map(asLink);
        return call(
          api.PUT("/organizations/{organization_id}/microsoft-roles", {
            params: { path },
            body: change(now),
          }),
        );
      }),
    onSuccess: () => {
      setLink({ tenant_id: "", entra_role: "", role_code: "analyst" });
      return refreshOrg(org.id, "role-links");
    },
  });
  const current: RoleLink[] = (links.data?.items ?? []).map(asLink);
  const error =
    addDomain.error ??
    verify.error ??
    removeDomain.error ??
    approveTenant.error ??
    removeTenant.error ??
    replaceLinks.error;

  return (
    <Section title={t("settings.company")} text={t("settings.companyText")}>
      <div className="grid gap-3">
        <h3 className="text-sm font-semibold">{t("settings.domains")}</h3>
        {(domains.data?.items ?? []).length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("settings.noDomains")}</p>
        ) : (
          <ul className="grid gap-3">
            {domains.data?.items.map((d) => (
              <li key={d.domain} className="grid gap-2 rounded-md border p-3 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">{d.domain}</span>
                  <Badge tone={d.verified_at ? "good" : "quiet"}>
                    {d.verified_at
                      ? t("settings.checked", { date: day(d.verified_at) })
                      : t("settings.notChecked")}
                  </Badge>
                </div>
                {!d.verified_at && (
                  <p className="text-muted-foreground">
                    {t("settings.publish")}{" "}
                    <code className="font-mono text-xs break-all">
                      {[d.dns_record.name, d.dns_record.type, d.dns_record.value].join(" ")}
                    </code>
                  </p>
                )}
                {canEdit && (
                  <div className="flex gap-2">
                    {!d.verified_at && (
                      <Button onClick={() => verify.mutate(d)} disabled={verify.isPending}>
                        {t("settings.checkNow")}
                      </Button>
                    )}
                    <Button variant="ghost" onClick={() => removeDomain.mutate(d)}>
                      {t("settings.removeDomain", { domain: d.domain })}
                    </Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {canEdit && (
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              if (domain.trim()) addDomain.mutate();
            }}
          >
            <Field label={t("settings.newDomain")} className="min-w-56 flex-1">
              {(control) => (
                <Input
                  {...control}
                  inputMode="url"
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                />
              )}
            </Field>
            <Button type="submit" disabled={addDomain.isPending}>
              {t("settings.addDomain")}
            </Button>
          </form>
        )}
      </div>
      {microsoft && (
        <div className="grid gap-3 border-t pt-4">
          <h3 className="text-sm font-semibold">{t("settings.tenants")}</h3>
          {(tenants.data?.items ?? []).length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("settings.noTenants")}</p>
          ) : (
            <ul className="grid gap-2">
              {tenants.data?.items.map((tenant) => (
                <li
                  key={tenant.tenant_id}
                  className="flex flex-wrap items-center justify-between gap-2 text-sm"
                >
                  <span className="font-mono text-xs">{tenant.tenant_id}</span>
                  {canEdit && (
                    <Button variant="ghost" onClick={() => removeTenant.mutate(tenant)}>
                      {t("settings.removeTenant")}
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          )}
          {canEdit && (
            <div>
              <Button onClick={() => approveTenant.mutate()} disabled={approveTenant.isPending}>
                {t("settings.approveTenant")}
              </Button>
            </div>
          )}
          <h3 className="text-sm font-semibold">{t("settings.roleLinks")}</h3>
          <p className="text-sm text-muted-foreground">{t("settings.roleLinksText")}</p>
          {current.length > 0 && (
            <DataTable
              caption={t("settings.roleLinks")}
              rows={current}
              rowKey={(l) => `${l.tenant_id}/${l.entra_role}/${l.role_code}`}
              columns={[
                { key: "entra", title: t("settings.entraRole"), cell: (l) => l.entra_role },
                { key: "ours", title: t("settings.ourRole"), cell: (l) => t(`roles.${l.role_code}.name`) },
              ]}
              actions={
                canEdit
                  ? (l) => (
                      <Button
                        variant="ghost"
                        onClick={() => replaceLinks.mutate((now) => now.filter((x) => !sameLink(x, l)))}
                      >
                        {t("settings.removeLink", { role: l.entra_role })}
                      </Button>
                    )
                  : undefined
              }
            />
          )}
          {canEdit && (tenants.data?.items ?? []).length > 0 && (
            <form
              className="grid gap-3 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end"
              onSubmit={(e) => {
                e.preventDefault();
                if (link.tenant_id && link.entra_role.trim())
                  replaceLinks.mutate((now) => [
                    ...now.filter((x) => !sameLink(x, link)),
                    { ...link, entra_role: link.entra_role.trim() },
                  ]);
              }}
            >
              <Field label={t("settings.tenant")}>
                {(control) => (
                  <NativeSelect
                    {...control}
                    value={link.tenant_id}
                    onChange={(e) => setLink({ ...link, tenant_id: e.target.value })}
                  >
                    <option value="">{t("settings.chooseTenant")}</option>
                    {tenants.data?.items.map((tenant) => (
                      <option key={tenant.tenant_id} value={tenant.tenant_id}>
                        {tenant.tenant_id}
                      </option>
                    ))}
                  </NativeSelect>
                )}
              </Field>
              <Field label={t("settings.entraRole")}>
                {(control) => (
                  <Input
                    {...control}
                    value={link.entra_role}
                    onChange={(e) => setLink({ ...link, entra_role: e.target.value })}
                  />
                )}
              </Field>
              <Field label={t("settings.ourRole")}>
                {(control) => (
                  <NativeSelect
                    {...control}
                    value={link.role_code}
                    onChange={(e) => setLink({ ...link, role_code: e.target.value as RoleLink["role_code"] })}
                  >
                    {LINKED_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {t(`roles.${r}.name`)}
                      </option>
                    ))}
                  </NativeSelect>
                )}
              </Field>
              <Button type="submit" disabled={replaceLinks.isPending}>
                {t("settings.addLink")}
              </Button>
            </form>
          )}
        </div>
      )}
      <FormMessage error={error} />
      {confirmDialog}
    </Section>
  );
}

/** The region's emergency accounts: platform owners only, as they belong to the region, not to a customer. */
/** The settings the Gateway uses: each published version, and which one each copy uses now. From step 1.17. */
function Published({ org }: { org: Organization }) {
  const { t } = useTranslation();
  const { moment } = useDates();
  const path = { organization_id: org.id };
  // Looked at again every few seconds, so a change is seen to reach each copy.
  const copies = useQuery({
    queryKey: ["org", org.id, "gateway-instances"],
    queryFn: () =>
      call(
        api.GET("/organizations/{organization_id}/gateway-instances", {
          params: { path, query: { limit: 50 } },
        }),
      ),
    refetchInterval: 5000,
  });
  const versions = useQuery({
    queryKey: ["org", org.id, "settings-releases"],
    queryFn: () =>
      call(
        api.GET("/organizations/{organization_id}/settings-releases", {
          params: { path, query: { limit: 5 } },
        }),
      ),
    refetchInterval: 5000,
  });
  const newest = versions.data?.items[0]?.version;
  return (
    <Section title={t("settings.published")} text={t("settings.publishedText")}>
      {copies.isPending || versions.isPending ? (
        <Loading rows={2} />
      ) : copies.isError || versions.isError ? (
        <Failed error={copies.error ?? versions.error} />
      ) : (
        <div className="grid gap-4">
          {copies.data.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("settings.noCopies")}</p>
          ) : (
            <DataTable
              caption={t("settings.copies")}
              rows={copies.data.items}
              rowKey={(c) => c.instance_name}
              columns={[
                { key: "name", title: t("settings.copy"), cell: (c) => c.instance_name },
                {
                  key: "version",
                  title: t("settings.inUse"),
                  cell: (c) => (
                    <Badge tone={c.settings_version === newest ? "good" : "quiet"}>
                      {t("settings.version", { version: c.settings_version })}
                    </Badge>
                  ),
                },
                { key: "since", title: t("settings.since"), cell: (c) => moment(c.confirmed_at) },
              ]}
            />
          )}
          {versions.data.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("settings.noVersions")}</p>
          ) : (
            <DataTable
              caption={t("settings.versions")}
              rows={versions.data.items}
              rowKey={(v) => String(v.version)}
              columns={[
                {
                  key: "version",
                  title: t("settings.versionTitle"),
                  cell: (v) => t("settings.version", { version: v.version }),
                },
                {
                  key: "published",
                  title: t("settings.publishedAt"),
                  cell: (v) => (v.published_at ? moment(v.published_at) : t("settings.notPublished")),
                },
              ]}
            />
          )}
        </div>
      )}
    </Section>
  );
}

function EmergencyAccounts() {
  const { t } = useTranslation();
  const { day } = useDates();
  const accounts = useQuery({
    queryKey: ["region", "emergency-accounts"],
    queryFn: () => call(api.GET("/region/emergency-accounts")),
  });
  return (
    <Section title={t("settings.emergency")} text={t("settings.emergencyText")}>
      {accounts.isPending ? (
        <Loading rows={2} />
      ) : accounts.isError ? (
        <Failed error={accounts.error} />
      ) : (
        <>
          <DataTable
            caption={t("settings.emergency")}
            rows={accounts.data}
            rowKey={(a) => a.user_id}
            columns={[
              { key: "name", title: t("settings.account"), cell: (a) => a.display_name },
              {
                key: "used",
                title: t("settings.lastUsed"),
                cell: (a) => (a.last_used_at ? day(a.last_used_at) : t("people.never")),
              },
              {
                key: "second",
                title: t("settings.secondStep"),
                cell: (a) => (
                  <Badge tone={a.has_second_factor ? "good" : "stop"}>
                    {a.has_second_factor ? t("common.on") : t("settings.notYet")}
                  </Badge>
                ),
              },
            ]}
          />
          {accounts.data.length < 2 ? (
            <p role="alert" className="rounded-md border border-destructive/40 p-3 text-sm">
              {t("settings.needTwo", { count: accounts.data.length })}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">{t("settings.twoAlways")}</p>
          )}
        </>
      )}
    </Section>
  );
}
