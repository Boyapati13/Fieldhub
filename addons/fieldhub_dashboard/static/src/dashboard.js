import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";
import { Component, onWillStart, proxy, useProps } from "@odoo/owl";

export class FieldHubDashboard extends Component {
    static template = "fieldhub_dashboard.Dashboard";
    props = useProps({ ...standardActionServiceProps });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({ data: null });
        onWillStart(async () => {
            this.state.data = await this.orm.call("fieldhub.dashboard", "get_data", []);
        });
    }

    open(resModel, name, domain) {
        this.action.doAction({ type: "ir.actions.act_window", name, res_model: resModel, domain,
                               views: [[false, "list"], [false, "form"]] });
    }

    record(resModel, resId) {
        this.action.doAction({ type: "ir.actions.act_window", res_model: resModel, res_id: resId,
                               views: [[false, "form"]] });
    }

    run(xmlId) {
        this.action.doAction(xmlId);
    }

    money(row) {
        return new Intl.NumberFormat(undefined, { style: "currency", currency: row.currency,
                                                  maximumFractionDigits: 0 }).format(row.value);
    }
}

registry.category("actions").add("fieldhub_dashboard", FieldHubDashboard);
