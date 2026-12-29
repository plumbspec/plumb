namespace Shop
{
    public static class Rules
    {
        public static string Allowed(string user)
        {
            if (user.Contains("a"))
            {
                return user;
            }
            return null;
        }
    }
}
