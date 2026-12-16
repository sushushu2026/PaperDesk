using System;
using System.Text;
using System.IO;
using System.Xml.Linq;
using System.Collections.Generic;
using System.Globalization;
using System.Web.Script.Serialization;
using RevisionDesk;

class TranslationBridge {
    static int Main(string[] args) {
        var baseDir = AppDomain.CurrentDomain.BaseDirectory;
        if (File.Exists(Path.Combine(baseDir,"portable.mode")))
            Preferences.OverridePath=Path.Combine(baseDir,"Data","RevisionDesk","preferences.xml");
        Console.InputEncoding = Encoding.UTF8;
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            return Execute(args);
        } catch (Exception error) {
            Console.Error.Write(error.Message);
            return 1;
        }
    }

    static void Validate(string name) {
        if (Array.IndexOf(new[] { "memory", "libre", "baidu", "youdao", "aliyun", "baiduLlm", "aliyunPro", "baiduLlmApi", "youdaoPro", "youdaoLite", "qwen-mt-plus", "qwen-mt-flash", "qwen-mt-lite" }, name) < 0)
            throw new ArgumentException("未知翻译服务。");
    }

    static string Get(XElement config, string key) {
        return (string)config.Attribute(key) ?? "";
    }

    static void ReadSettings(string name) {
        Validate(name);
        var config = Preferences.Read();
        var fields = new Dictionary<string, string> {
            { "id", Get(config, TranslationQuota.CredentialsProvider(name)+"Id") },
            { "endpoint", Get(config, (name=="aliyun"||name=="aliyunPro") ? "aliyunEndpoint" : TranslationQuota.CredentialsProvider(name)=="qwen" ? "qwenEndpoint" : "endpoint") },
            { "tier", Get(config, "baiduTier") },
            { "trial", Get(config, "youdaoTrial") },
            { "scene", Get(config, "aliyunProScene") }
        };
        Console.Write(new JavaScriptSerializer().Serialize(fields));
    }

    static void WriteSettings(string name) {
        Validate(name);
        var fields = new JavaScriptSerializer().Deserialize<Dictionary<string,string>>(Console.In.ReadToEnd());
        var config = Preferences.Read();
        string endpoint = fields["endpoint"].Trim();
        string secret = fields["secret"].Trim();
        if(TranslationQuota.KeyOnly(name)){
            string owner=TranslationQuota.CredentialsProvider(name);
            if(secret.Length==0&&DomesticTranslation.ReadSecret(config,owner).Length==0)throw new IOException("请输入 API Key。");
            if(owner=="qwen"){ModelTranslation.QwenEndpoint(endpoint);config.SetAttributeValue("qwenEndpoint",endpoint);}
            if(secret.Length>0)config.SetAttributeValue(owner+"Secret",DomesticTranslation.StoreSecret(secret));
        } else if (TranslationQuota.Tracked(name)||ModelTranslation.Supported(name)) {
            string id = fields["id"].Trim();
            if (id.Length==0) throw new IOException("请输入账号 ID。");
            if (secret.Length==0 && (id!=Get(config,TranslationQuota.CredentialsProvider(name)+"Id") || DomesticTranslation.ReadSecret(config,TranslationQuota.CredentialsProvider(name)).Length==0))
                throw new IOException("请为此账号输入密钥。");
            config.SetAttributeValue(TranslationQuota.CredentialsProvider(name)+"Id",id);
            if (secret.Length>0) config.SetAttributeValue(TranslationQuota.CredentialsProvider(name)+"Secret",DomesticTranslation.StoreSecret(secret));
            if (name=="aliyun"||name=="aliyunPro") {
                if(name=="aliyunPro")config.SetAttributeValue("aliyunProScene",AliyunTranslation.ProfessionalScene(fields["scene"]));
                AliyunTranslation.Endpoint(endpoint);
                config.SetAttributeValue("aliyunEndpoint", endpoint);
            } else if (name=="baidu") {
                int tier;
                if (!Int32.TryParse(fields["tier"],out tier) || tier<0 || tier>2) throw new IOException("请选择百度额度档位。");
                config.SetAttributeValue("baiduTier",tier);
            } else if (name=="youdao") {
                decimal trial;
                if (!Decimal.TryParse(fields["trial"],NumberStyles.AllowDecimalPoint,CultureInfo.InvariantCulture,out trial)
                    || trial<0 || trial>100000) throw new IOException("请输入有效的有道体验金金额。");
                config.SetAttributeValue("youdaoTrial",trial);
            }
        } else if (name=="libre") {
            Uri uri;
            if(!Uri.TryCreate(endpoint,UriKind.Absolute,out uri) || (uri.Scheme!="http" && uri.Scheme!="https")
                || uri.UserInfo.Length>0 || uri.Query.Length>0 || uri.Fragment.Length>0)
                throw new IOException("请输入有效的 LibreTranslate 服务地址。");
            config.SetAttributeValue("endpoint",endpoint);
            if (secret.Length>0) config.SetAttributeValue("key",secret);
        }
        config.SetAttributeValue("provider", name);
        Preferences.Write(config);
    }

    static int Execute(string[] args) {
            if (args.Length == 2 && args[0] == "--settings") {
                ReadSettings(args[1]);
                return 0;
            }
            if (args.Length == 2 && args[0] == "--save-settings") {
                WriteSettings(args[1]);
                return 0;
            }
            if (args.Length == 2 && args[0] == "--set-provider") {
                string name = args[1];
                Validate(name);
                var config = Preferences.Read();
                config.SetAttributeValue("provider", name);
                Preferences.Write(config);
            }
            if (args.Length > 0 && (args[0] == "--state" || args[0] == "--set-provider")) {
                var config = Preferences.Read();
                string provider = (string)config.Attribute("provider") ?? "memory";
                if (!TranslationQuota.Tracked(provider))
                    Console.WriteLine(provider + "\t" + (ModelTranslation.Supported(provider)&&!DomesticTranslation.Configured(config,provider)?"未配置":"额度由服务端管理"));
                else if (!DomesticTranslation.Configured(config,provider))
                    Console.WriteLine(provider + "\t未配置");
                else {
                    var meter = TranslationQuota.Snapshot(config, provider, DateTimeOffset.UtcNow);
                    Console.WriteLine("{0}\t剩余 {1:N0} 字符", provider, meter.Remaining);
                }
                return 0;
            }
            if (args.Length == 1 && args[0] == "--quota") {
                var config = Preferences.Read();
                string provider = (string)config.Attribute("provider") ?? "memory";
                Console.WriteLine("当前服务  " + TranslationQuota.Name(provider));
                string baiduModel=provider=="baiduLlmApi"||(!DomesticTranslation.Configured(config,"baiduLlm")&&DomesticTranslation.Configured(config,"baiduLlmApi"))?"baiduLlmApi":"baiduLlm";
                foreach (string name in new[] { "baidu", "youdao", "aliyun", baiduModel, "aliyunPro" }) {
                    if (!DomesticTranslation.Configured(config,name)) {
                        Console.WriteLine(TranslationQuota.Name(name) + "  未配置");
                        continue;
                    }
                    var meter = TranslationQuota.Snapshot(config, name, DateTimeOffset.UtcNow);
                    Console.WriteLine("{0}  剩余 {1:N0} / {2:N0} 字符  {3}", TranslationQuota.Name(name), meter.Remaining, meter.Limit, TranslationQuota.Billing(name));
                }
                if (ModelTranslation.Supported(provider))
                    Console.WriteLine("当前模型按云端 token 用量计费，余量以服务控制台为准。");
                return 0;
            }
            System.Net.ServicePointManager.SecurityProtocol |= System.Net.SecurityProtocolType.Tls12;
            var current = Preferences.Read();
            string active = (string)current.Attribute("provider") ?? "memory";
            if (args.Length == 2 && args[0] == "--expect" && args[1] != active)
                throw new IOException("翻译服务已变更，请重新选取。");
            Console.Write(Files.Translate(Console.In.ReadToEnd(), "en", "zh-CN"));
            return 0;
    }
}
