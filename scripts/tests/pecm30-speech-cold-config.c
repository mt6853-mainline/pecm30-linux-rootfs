#include <wp/wp.h>
#include "component-rule-actual.inc"

int
main (int count, char **arguments)
{
    g_autoptr(GError) error = NULL;
    g_autoptr(WpConf) configuration = NULL;
    g_autoptr(WpSpaJson) components = NULL, rules = NULL;
    g_autoptr(WpIterator) iterator = NULL;
    g_auto(GValue) item = G_VALUE_INIT;

    if (count != 2)
        return 64;
    wp_init (WP_INIT_ALL);
    configuration = wp_conf_new_open (arguments[1], NULL, &error);
    g_assert_no_error (error);
    g_assert_nonnull (configuration);
    components = wp_conf_get_section (configuration, "wireplumber.components");
    rules = wp_conf_get_section (configuration, "wireplumber.components.rules");
    g_assert_nonnull (components);
    g_assert_nonnull (rules);
    iterator = wp_spa_json_new_iterator (components);
    for (; wp_iterator_next (iterator, &item); g_value_unset (&item)) {
        g_autoptr(WpProperties) properties = wp_properties_new_json (g_value_get_boxed (&item));
        const gchar *keys[] = {"provides", "name", "type", "requires", "wants", "before", "after"};

        g_assert_true (wp_json_utils_match_rules (rules, properties, component_rule_match_cb, properties, &error));
        g_assert_no_error (error);
        for (guint index = 0; index < G_N_ELEMENTS (keys); index++) {
            const gchar *value = wp_properties_get (properties, keys[index]);

            g_print ("%s%s", index ? "\t" : "", value ? value : "");
        }
        g_print ("\n");
    }
    return 0;
}
