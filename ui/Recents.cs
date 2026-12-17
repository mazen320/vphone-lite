using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;

namespace Lite {
    internal sealed partial class Launcher {
        const int RecentLimit=6;
        List<string> recentFolders;

        static string RecentPath(string path) {
            if(path==null)return null;
            path=path.TrimEnd('\\','/');
            return SavedFolder(path)?path:null;
        }

        List<string> PhoneFolders() {
            if(recentFolders!=null)return recentFolders;
            recentFolders=new List<string>();
            // LoadChoices reads phone.txt from earlier versions. A disconnected
            // drive should still appear in the list, so only validate the path.
            var last=RecentPath(phone);
            if(last!=null)recentFolders.Add(last);
            try {
                string file=Setting("recents");
                if(File.Exists(file))foreach(var line in File.ReadLines(file)) {
                    var path=RecentPath(line);
                    if(path!=null && !recentFolders.Contains(path,StringComparer.OrdinalIgnoreCase))
                        recentFolders.Add(path);
                    if(recentFolders.Count==RecentLimit)break;
                }
            } catch(IOException) {} catch(UnauthorizedAccessException) {} catch(System.Security.SecurityException) {}
            phone=recentFolders.FirstOrDefault();
            return recentFolders;
        }

        // Keep the list usable in this session even if saving a preference fails.
        void SavePhoneSetting(string key,params string[] lines) {
            try { Save(key,lines); }
            catch(IOException) {} catch(UnauthorizedAccessException) {} catch(System.Security.SecurityException) {}
        }

        void ChangeRecent(string path,bool remember) {
            path=RecentPath(path);
            if(path==null)return;
            var folders=PhoneFolders();
            int removed=folders.RemoveAll(p=>String.Equals(p,path,StringComparison.OrdinalIgnoreCase));
            if(remember)folders.Insert(0,path);
            else if(removed==0)return;
            if(folders.Count>RecentLimit)folders.RemoveAt(RecentLimit);
            phone=folders.FirstOrDefault();
            SavePhoneSetting("phone",folders.Take(1).ToArray());
            SavePhoneSetting("recents",folders.ToArray());
        }

        internal string[] RecentPhones() { return PhoneFolders().ToArray(); }
        internal void RememberPhone(string path) { ChangeRecent(path,true); }
        internal void ForgetPhone(string path) { ChangeRecent(path,false); }
    }
}
