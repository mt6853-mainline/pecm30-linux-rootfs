static int voltage_votes[3];
static int sync_failure = -1;
static bool ignore_sync;

static int regulator_set_voltage(struct regulator *supply, int minimum, int maximum)
{
	int result = record('s', supply->id, 0, minimum, maximum);

	assert(minimum == maximum);
	if (!result && voltage_votes[supply->id] != minimum) {
		voltage_votes[supply->id] = minimum;
		supply->microvolts = minimum;
	}
	return result;
}

static int regulator_sync_voltage(struct regulator *supply)
{
	int result = record('y', supply->id, 0, 0, voltage_votes[supply->id]);

	if (result)
		return result;
	if ((int)supply->id == sync_failure)
		return -EIO;
	assert(voltage_votes[supply->id] > 0);
	if (!ignore_sync)
		supply->microvolts = voltage_votes[supply->id];
	return 0;
}
